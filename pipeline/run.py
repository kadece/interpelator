"""Orkiestracja: BIP -> metadane -> kluby -> OCR -> tagi -> lokalizacja -> podsumowania -> strony."""
import argparse
import datetime as dt
import json
import os
import re
import sys
import traceback
import time

from . import build, classify, config, fetch, gazetteer, geo, http, kluby, llm, ocr, parse, summarize


def load_documents() -> list:
    path = config.DATA_DIR / "interpelacje.json"
    if not path.exists():
        return []
    with open(path, encoding="utf-8") as handle:
        return json.load(handle)


def save_documents(documents: list) -> None:
    config.DATA_DIR.mkdir(parents=True, exist_ok=True)
    documents.sort(key=lambda d: (kluby.iso_date(d.get("data")) or "", d.get("id") or ""), reverse=True)
    path = config.DATA_DIR / "interpelacje.json"
    pending = path.with_suffix(".json.tmp")
    with open(pending, "w", encoding="utf-8") as handle:
        json.dump(documents, handle, ensure_ascii=False, indent=1)
    pending.replace(path)


def load_radni() -> list:
    path = config.DATA_DIR / "radni.json"
    if not path.exists():
        return []
    with open(path, encoding="utf-8") as handle:
        return (json.load(handle) or {}).get("radni", [])


def _detail_needed(document, full_scan: bool) -> bool:
    if document is None or full_scan:
        return True
    if document.get("status") != "udzielono":
        return True  # odpowiedz moga wlasnie nadplynac
    # brak tekstu z OCR nie wymaga ponownego pobrania strony: linki do PDF są już w bazie,
    # OCR je weźmie (wcześniej każdy przebieg pobierał na nowo setki stron - ~20 min)
    if document.get("status") == "udzielono" and not document.get("pdf_odpowiedz_url"):
        return True  # odpowiedź oznaczona, ale bez linku - spróbujmy go dociągnąć
    return False


def _merge(existing, fields: dict, today: str) -> dict:
    if existing is None:
        document = dict(fields)
        document["pierwsze_pobranie"] = today
        document["created"] = today
        return document
    if existing.get("pdf_pismo_url") != fields.get("pdf_pismo_url"):
        existing.pop("ocr_review", None)
        existing["tresc"] = None
        existing["tematy_llm_proba"] = False  # nowa treść -> kategorie z modelu od nowa
    if existing.get("pdf_odpowiedz_url") != fields.get("pdf_odpowiedz_url"):
        existing.pop("ocr_odpowiedz_review", None)
        existing["tresc_odpowiedzi"] = None
        existing["podsumowanie_odpowiedz"] = None
    if existing.get("status") != "udzielono" and fields.get("status") == "udzielono":
        existing["tresc_odpowiedzi"] = None
        existing["podsumowanie_odpowiedz"] = None
    for key, value in fields.items():
        if value is not None:
            existing[key] = value
    existing["updated"] = today
    return existing


CHECKPOINT_EVERY = 10


def _needs_ocr_pismo(document: dict) -> bool:
    return bool(not document.get("tresc") and document.get("pdf_pismo_url"))


def _needs_ocr_odpowiedz(document: dict) -> bool:
    return bool(document.get("status") == "udzielono" and not document.get("tresc_odpowiedzi")
                and document.get("pdf_odpowiedz_url"))


def _needs_paid_work(document: dict, with_geo: bool = True) -> bool:
    """Czy pismo czeka na płatny etap (OCR albo model). with_geo=False: bez etapu miejsc."""
    return (_needs_ocr_pismo(document) or _needs_ocr_odpowiedz(document)
            or not document.get("tematy_llm_proba")
            or (with_geo and document.get("lok_wzmianki_zrodlo") != "llm")
            or document.get("podsumowanie_pismo") is None
            or (document.get("status") == "udzielono" and not document.get("podsumowanie_odpowiedz")))


def select_paid(documents: list, scope_ids=None, max_process=None, with_geo: bool = True,
                since: str = None) -> set:
    """ID pism, dla których w tym przebiegu wolno wołać OCR i model (płatne).

    scope_ids  - tylko te pisma (np. próbka z --max-docs); None = cała baza,
    max_process - najwyżej tyle pism (najnowsze najpierw) spośród czekających na płatny etap,
    since      - tylko pisma z datą od tego dnia (automat: nowe pisma; stare idą trybem wsadowym).
    Pisma z wysłanych, nieodebranych paczek trybu wsadowego są pomijane (już opłacone).
    Pozostałe pisma przechodzą tylko darmowe etapy (słowniki, przeliczenie punktów).
    """
    from . import wsad  # lokalnie: wsad importuje run
    busy = wsad.pending_ids()
    candidates = [d for d in documents if (scope_ids is None or d["id"] in scope_ids) and d["id"] not in busy
                  and (not since or (kluby.iso_date(d.get("data")) or "9999") >= since)]
    candidates.sort(key=lambda d: (kluby.iso_date(d.get("data")) or "", d.get("id") or ""), reverse=True)
    if max_process is not None:
        candidates = [d for d in candidates if _needs_paid_work(d, with_geo)][:max_process]
    return {d["id"] for d in candidates}


def paid_plan(documents: list, paid_ids: set, with_geo: bool = True) -> dict:
    """Szacunek płatnej pracy: liczba PDF-ów do OCR i pism do modelu."""
    chosen = [d for d in documents if d["id"] in paid_ids]
    return {
        "pisma": len(chosen),
        "ocr_pism": sum(1 for d in chosen if _needs_ocr_pismo(d)),
        "ocr_odpowiedzi": sum(1 for d in chosen if _needs_ocr_odpowiedz(d)),
        "do_modelu": sum(1 for d in chosen if _needs_paid_work(d, with_geo)),
    }


def needs_classify(document: dict, refreshed_ids, paid: bool) -> bool:
    """Kategorie: nowe pisma oraz (raz) pisma sklasyfikowane wcześniej bez modelu.

    Ponowne pobranie strony (pisma czekające na odpowiedź) nie zmienia treści pisma,
    więc nie nadpisuje kategorii z modelu słownikiem.
    """
    if not document.get("tematy"):
        return True
    if paid and document.get("tresc") and not document.get("tematy_llm_proba"):
        return True
    return document["id"] in refreshed_ids and document.get("tematy_zrodlo") != "llm"


def _attachments(doc, mode):
    """W trybie lokalnym omijaj słabe skany, w review wybieraj tylko je."""
    for kind, field, prefix, needed in (
        ("pismo", "tresc", "ocr", _needs_ocr_pismo),
        ("odpowiedz", "tresc_odpowiedzi", "ocr_odpowiedz", _needs_ocr_odpowiedz),
    ):
        if needed(doc) and bool(doc.get(prefix + "_review")) == (mode == "review"):
            yield kind, field, prefix


def select_ocr(documents, scope_ids, limit, mode):
    from . import wsad
    busy = wsad.pending_ids()
    waiting = [d for d in documents if d["id"] not in busy
               and (scope_ids is None or d["id"] in scope_ids)
               and any(_attachments(d, mode))]
    waiting.sort(key=lambda d: (-d.get("ocr_retries", 0), kluby.iso_date(d.get("data")) or "",
                                d["id"]), reverse=True)
    return {d["id"] for d in waiting[:limit]}


def _drain_local(catalog, first, scope_ids, limit, checkpoint, deadline):
    """Jedna próba na pismo w przebiegu, również przy trwałym błędzie BIP."""
    remaining = set(catalog) if scope_ids is None else set(scope_ids)
    batch = first
    changed = set()
    number = 1
    while batch and time.monotonic() < deadline:
        print("OCR lokalny, partia %d: %d pism" % (number, len(batch)), flush=True)
        changed.update(_process_ocr(catalog, batch, "local", checkpoint, deadline=deadline))
        checkpoint()
        remaining.difference_update(batch)
        batch = select_ocr(list(catalog.values()), remaining, limit, "local")
        number += 1
    pending = select_ocr(list(catalog.values()), scope_ids, None, "local")
    print("Pozostalo do lokalnego OCR: %d pism" % len(pending), flush=True)
    return changed


def _process_ocr(catalog, ids, mode, checkpoint, *, deadline=None):
    if ids and mode == "local":
        ocr.check_local()
    changed = set()
    for i, key in enumerate(sorted(ids), 1):
        if deadline is not None and time.monotonic() >= deadline:
            print("Koniec czasu na OCR, przechodzę do publikacji.", flush=True)
            break
        doc = catalog[key]
        for kind, field, prefix in _attachments(doc, mode):
            pdf = doc["pdf_" + kind + "_url"]
            if mode == "review":
                # Zatrzymaj partię po błędzie API i zachowaj wcześniejsze wyniki.
                try:
                    text = ocr._ocr_mistral(pdf)
                    if not text.strip():
                        raise RuntimeError("Pusty wynik Mistral OCR")
                except Exception:
                    checkpoint()
                    raise
                engine, quality = "mistral-ocr", ocr.ocr_quality(text)
            else:
                try:
                    text, engine, quality = ocr.document_text(
                        pdf, doc.get("docx_" + kind + "_url"), local_only=True)
                except Exception as error:
                    doc["ocr_retries"] = doc.get("ocr_retries", 0) + 1
                    print("  ! OCR %s %s: %s" % (key, kind, error))
                    continue
            doc[prefix + "_engine"] = engine
            doc[prefix + "_quality"] = quality
            if engine == "tesseract" and ocr.needs_review(text):
                doc[prefix + "_review"] = True
                continue
            doc[field] = text
            doc.pop(prefix + "_review", None)
            changed.add(key)
        if not any(_attachments(doc, mode)):
            doc.pop("ocr_retries", None)
        if i % CHECKPOINT_EVERY == 0:
            checkpoint()
    return changed


def _ocr_documents(catalog: dict, paid_ids: set, checkpoint=None) -> None:
    done = 0
    for document in catalog.values():
        if document["id"] not in paid_ids:
            continue
        if not (_needs_ocr_pismo(document) or _needs_ocr_odpowiedz(document)):
            continue
        done += 1
        if checkpoint and done % CHECKPOINT_EVERY == 0:
            checkpoint()
        if _needs_ocr_pismo(document):
            try:
                text, engine, quality = ocr.document_text(document["pdf_pismo_url"], document.get("docx_pismo_url"))
            except RuntimeError as error:
                print("  ! OCR pisma %s: %s" % (document["id"], error))
                text = None
            if text:
                document["tresc"] = text
                document["ocr_engine"] = engine
                document["ocr_quality"] = quality
        if _needs_ocr_odpowiedz(document):
            try:
                text, engine, quality = ocr.document_text(document["pdf_odpowiedz_url"],
                                                         document.get("docx_odpowiedz_url"))
            except RuntimeError as error:
                print("  ! OCR odpowiedzi %s: %s" % (document["id"], error))
                text = None
            if text:
                document["tresc_odpowiedzi"] = text
                document["ocr_odpowiedz_engine"] = engine
                document["ocr_odpowiedz_quality"] = quality


def _locate_documents(documents: list, gaz, use_llm: bool, paid_ids=None) -> None:
    """paid_ids=None: model dla wszystkich (gdy use_llm); inaczej tylko dla tych pism."""
    if gaz is None:
        print("  ! Brak data/geo/gazetteer.json - pomijam lokalizacje (uruchom z --refresh-geo)")
        return
    for document in documents:
        allowed = use_llm and (paid_ids is None or document["id"] in paid_ids)
        geo.locate(document, gaz, use_llm=allowed)


def _summaries(documents: list, paid_ids=None, checkpoint=None) -> None:
    done = 0
    for document in documents:
        if paid_ids is not None and document["id"] not in paid_ids:
            continue
        need = document.get("podsumowanie_pismo") is None and document.get("tresc")
        if document.get("status") == "udzielono" and document.get("tresc_odpowiedzi"):
            need = need or not document.get("podsumowanie_odpowiedz")
        if need:
            summarize.summarize(document)
            done += 1
            if checkpoint and done % CHECKPOINT_EVERY == 0:
                checkpoint()


def write_review(documents: list, today: str, failed: list = None) -> str:
    """data/do_sprawdzenia.md - lokalizacje do recznej kontroli + statystyki."""
    by_status = {}
    for document in documents:
        status = document.get("lokalizacja_status") or "nieprzetworzone"
        by_status[status] = by_status.get(status, 0) + 1
    by_club = {}
    for document in documents:
        for code in document.get("kluby") or ["inne"]:
            by_club[code] = by_club.get(code, 0) + 1
    lines = [
        "# Do sprawdzenia (stan na %s)" % today,
        "",
        "Dokumentów: %d · na mapie: %d · bez miejsca: %d · nierozpoznane: %d" % (
            len(documents), by_status.get("ok", 0), by_status.get("brak", 0), by_status.get("nierozpoznane", 0)),
        "",
        "Kluby: " + ", ".join("%s %d" % item for item in sorted(by_club.items())),
        "",
        "Poprawki wpisuj w `overrides.yml` (pole `lokalizacje`) albo dopisz miejsce do `config/miejsca.yml`.",
        "",
        "## Nierozpoznane miejsca",
        "",
    ]
    flagged = [d for d in documents if d.get("lokalizacja_status") == "nierozpoznane"]
    approximate = [d for d in documents if d.get("lokalizacja_status") == "ok" and d.get("lokalizacja_problemy")]
    for document in flagged:
        lines.append("- [%s](%s) — %s — %s" % (document["id"], document.get("url_bip", ""),
                                               (document.get("temat") or "")[:120],
                                               "; ".join(document.get("lokalizacja_problemy") or [])))
    if not flagged:
        lines.append("_brak_")
    lines += ["", "## Na mapie, ale część wzmianek odrzucona", ""]
    for document in approximate:
        lines.append("- [%s](%s) — %s" % (document["id"], document.get("url_bip", ""),
                                         "; ".join(document["lokalizacja_problemy"])))
    if not approximate:
        lines.append("_brak_")
    if failed:
        lines += ["", "## Nie udało się pobrać strony pisma (ponowienie w następnym przebiegu)", ""]
        for entry, reason in failed:
            lines.append("- [%s](%s) — %s" % (entry["id"], entry.get("url_bip", ""), reason))
    # "Niezrzeszeni" to poprawna wartość pola „Klub” w BIP (grupa „inne” na mapie),
    # więc nie trafia do sekcji „Nierozpoznany klub” — tam mają być tylko pisma,
    # których klubu nie da się rozpoznać z BIP ani z config/radni.yml.
    unknown_club = [d for d in documents
                    if "inne" in (d.get("kluby") or ["inne"])
                    and "niezrzesz" not in kluby.normalize(d.get("klub") or "")]
    if unknown_club:
        lines += ["", "## Nierozpoznany klub (sprawdź config/kluby.yml)", ""]
        for document in unknown_club:
            lines.append("- [%s](%s) — %s" % (document["id"], document.get("url_bip", ""),
                                             ", ".join(document.get("radni") or []) or "brak radnego"))
    # pisma ogólne (budżet, linie autobusowe) słusznie nie mają miejsca, ale lista pozwala
    # wyłapać te, w których słownik/model przeoczył ulicę albo obiekt
    without = [d for d in documents if d.get("lokalizacja_status") == "brak"]
    lines += ["", "## Bez miejsca (pismo nie wymienia ulicy ani obiektu - do przejrzenia)", ""]
    for document in without:
        area = ", ".join(document.get("obszary") or [])
        lines.append("- [%s](%s) — %s%s" % (document["id"], document.get("url_bip", ""),
                                           (document.get("temat") or "")[:120],
                                           " — obszar z tekstu: %s" % area if area else ""))
    if not without:
        lines.append("_brak_")
    text = "\n".join(lines) + "\n"
    (config.DATA_DIR / "do_sprawdzenia.md").write_text(text, encoding="utf-8")
    return text


def _main() -> None:
    parser = argparse.ArgumentParser(description="Aktualizacja danych: interpelacje Rady m.st. Warszawy")
    parser.add_argument("--mode", choices=("local", "review", "api"), default="local",
                        help="local: bez API, review: tylko słabe skany, api: dawny tryb z modelem")
    parser.add_argument("--drain-local", action="store_true",
                        help="powtarzaj lokalne partie do wyczerpania kolejki lub 5 godzin od startu")
    parser.add_argument("--full", action="store_true", help="pelny reskan stron szczegolow")
    parser.add_argument("--no-ocr", action="store_true", help="pomin OCR skanow")
    parser.add_argument("--no-llm", action="store_true", help="pomin model jezykowy (tagi, miejsca, podsumowania)")
    parser.add_argument("--max-pages", type=int, default=None, help="limit stron listy (testy)")
    parser.add_argument("--max-docs", type=int, default=None,
                        help="limit dokumentow z BIP (proba); OCR i model tylko dla nich")
    parser.add_argument("--max-process", type=int, default=None,
                        help="najwyzej tyle pism z OCR/modelem w tym przebiegu (reszta w kolejnych)")
    parser.add_argument("--plan", action="store_true",
                        help="tylko pokaz, ile PDF-ow pojdzie do OCR i ile pism do modelu (bez kosztow)")
    parser.add_argument("--build-only", action="store_true", help="tylko przebudowa stron (bez BIP)")
    parser.add_argument("--relocate", action="store_true", help="bez BIP: ponowna lokalizacja i przebudowa stron")
    parser.add_argument("--refresh-geo", action="store_true", help="pobierz na nowo granice/ulice/adresy z OSM")
    parser.add_argument("--nowsze-niz-dni", type=int, default=None,
                        help="platny etap tylko dla pism z ostatnich N dni (automat; starsze lata: tryb wsadowy)")
    parser.add_argument("--no-geo", action="store_true",
                        help="bez slownika OSM i lokalizacji (np. gdy Overpass nie dziala); miejsca w kolejnym przebiegu")
    parser.add_argument("--probe-kluby", action="store_true", help="wypisz ID kategorii klubow z wyszukiwarki BIP")
    args = parser.parse_args()
    if args.drain_local:
        if args.mode != "local" or args.no_ocr or args.plan or args.relocate or args.build_only:
            parser.error("--drain-local wymaga lokalnego OCR")
        deadline = time.monotonic() + 5 * 3600
        if args.max_process is None:
            args.max_process = 250
    config.load_secrets()
    today = dt.date.today().isoformat()
    since = ((dt.date.today() - dt.timedelta(days=args.nowsze_niz_dni)).isoformat()
             if args.nowsze_niz_dni else None)

    if args.probe_kluby:
        for category_id, label in fetch.probe_club_categories():
            print("%10d  %s" % (category_id, label))
        return

    # bez numeru i tematu = BIP zamiast strony pisma oddał listę wyszukiwania (zapytania 1-3)
    catalog = {d["id"]: d for d in load_documents() if d.get("numer") is not None or d.get("temat")}
    radni = load_radni()
    clubs_cfg = kluby.load_clubs()
    radni_cfg = kluby.load_radni()
    if args.max_process is not None and args.max_process < 1:
        parser.error("--max-process musi być dodatni")
    if args.mode != "local" and not args.plan and not args.build_only:
        if args.max_process is None:
            parser.error("Dla API podaj limit --max-process")
        if args.mode == "review" and not ocr.mistral_available():
            parser.error("Brak MISTRAL_API_KEY")
    use_llm = args.mode == "api" and not args.no_llm and llm.available()

    if args.refresh_geo:
        gazetteer.refresh()
    gaz_data = None if args.no_geo else gazetteer.load(
        refresh_if_stale=not (args.build_only or args.relocate or args.plan))
    gaz = geo.Gazetteer(gaz_data, geo.load_places_cfg()) if gaz_data else None

    if args.build_only or args.relocate:
        documents = list(catalog.values())
        for document in documents:
            kluby.assign(document, clubs_cfg, radni_cfg)
        if args.relocate:
            paid_ids = select_paid(documents, None, args.max_process) if args.max_process else None
            _locate_documents(documents, gaz, use_llm, paid_ids)
        classify.apply_overrides(documents, classify.load_overrides())
        if args.relocate:
            save_documents(documents)
            write_review(documents, today)
        build.build_site(documents, clubs_cfg, gaz_data)
        print("Strony przebudowane (%d dokumentow)" % len(documents))
        return

    club_ids = None
    if clubs_cfg.get("pobieranie") == "per_klub":
        club_ids = [c["bip_id"] for c in (clubs_cfg.get("kluby") or {}).values() if c.get("bip_id")]
    date_from = config.date_from()
    print("Zakres: pisma od %s (config/zakres.yml)" % date_from)
    listing = fetch.fetch_all(max_pages=args.max_pages or 400, club_ids=club_ids, date_from=date_from)
    if args.max_docs:
        listing = listing[:args.max_docs]
    print("BIP: %d dokumentow (w bazie: %d)" % (len(listing), len(catalog)))

    # zakres płatnej pracy: próbka (--max-docs) -> tylko pisma z próbki
    scope_ids = {entry["id"] for entry in listing} if args.max_docs else None

    def choose(rows):
        if args.mode == "api":
            return select_paid(rows, scope_ids, args.max_process, not args.no_geo, since)
        # --nowsze-niz-dni ogranicza płatny model, nie lokalne uzupełnianie archiwum.
        return select_ocr(rows, scope_ids, args.max_process, args.mode)

    if args.plan:
        known = list(catalog.values())
        new = [e for e in listing if e["id"] not in catalog]
        plan = paid_plan(known, choose(known), not args.no_geo)
        if not use_llm:
            plan["do_modelu"] = 0
        print("PLAN (bez kosztow): nowych pism z BIP: %d (ich PDF-y dojda do OCR)" % len(new))
        print("  z bazy: pism w partii: %(pisma)d, OCR pism: %(ocr_pism)d, "
              "OCR odpowiedzi: %(ocr_odpowiedzi)d, do modelu: %(do_modelu)d" % plan)
        print("  model: %s" % (llm.provider() if use_llm else "wylaczony"))
        return

    taxonomy = classify.load_taxonomy()
    refreshed_ids = []
    failed = []
    for entry in listing:
        existing = catalog.get(entry["id"])
        if not _detail_needed(existing, args.full):
            continue
        try:
            html = http.get_text(entry["url_bip"])
        except RuntimeError as error:
            # np. 404 - BIP ma na liście link do strony, której nie ma; ponowimy w następnym przebiegu
            status = re.search(r"HTTP \d+", str(error))
            failed.append((entry, status.group(0) if status else str(error)[:120]))
            print("! %s: %s" % (entry["id"], failed[-1][1]))
            continue
        fields = parse.parse_detail(html, entry["url_bip"])
        if fields.get("numer") is None and not fields.get("temat"):
            failed.append((entry, "BIP zwrócił listę wyszukiwania zamiast strony pisma"))
            print("! %s: %s" % (entry["id"], failed[-1][1]))
            continue
        fields["id"] = entry["id"]
        fields["slug"] = entry["slug"]
        fields.setdefault("url_bip", entry["url_bip"])
        if not fields.get("typ"):
            fields["typ"] = entry["typ"]
        catalog[entry["id"]] = _merge(existing, fields, today)
        refreshed_ids.append(entry["id"])
        if len(refreshed_ids) % 50 == 0:
            save_documents(list(catalog.values()))
        print("+ %s: %s" % (entry["id"], fields.get("temat") or "?"))

    documents = list(catalog.values())
    for document in documents:
        kluby.assign(document, clubs_cfg, radni_cfg)

    paid_ids = choose(documents)
    plan = paid_plan(documents, paid_ids, not args.no_geo)
    if not use_llm:
        plan["do_modelu"] = 0
    print("Tryb: %s" % args.mode)
    print("Partia: %(pisma)d pism, OCR pism: %(ocr_pism)d, OCR odpowiedzi: %(ocr_odpowiedzi)d, "
          "do modelu: %(do_modelu)d" % plan, flush=True)

    def checkpoint():
        # zapis w trakcie: przerwany przebieg nie traci opłaconego OCR/modelu
        save_documents(list(catalog.values()))
        print("  (zapisano stan)", flush=True)

    if not args.no_ocr:
        checkpoint()
        if args.mode == "api":
            _ocr_documents(catalog, paid_ids, checkpoint)
        else:
            if args.drain_local:
                changed = _drain_local(catalog, paid_ids, scope_ids, args.max_process, checkpoint, deadline)
            else:
                changed = _process_ocr(catalog, paid_ids, args.mode, checkpoint)
            refreshed_ids.extend(changed.difference(refreshed_ids))
            print("Do weryfikacji OCR: %d pism" % len(select_ocr(documents, None, None, "review")))
        checkpoint()

    for document in documents:
        paid = use_llm and document["id"] in paid_ids
        if needs_classify(document, refreshed_ids, paid):
            classify.classify(document, taxonomy, use_llm=paid)

    _locate_documents(documents, gaz, use_llm, paid_ids)
    checkpoint()
    if use_llm:
        _summaries(documents, paid_ids, checkpoint)

    classify.apply_overrides(documents, classify.load_overrides())
    save_documents(documents)
    build.build_site(documents, clubs_cfg, gaz_data)
    review = write_review(documents, today, failed)

    for stale in ("diag.log", "bip_probe.log"):
        stale_path = config.DATA_DIR / stale
        if stale_path.exists():
            stale_path.unlink()

    answered = sum(1 for d in documents if d.get("status") == "udzielono")
    weak = [d["id"] for d in documents
            if d.get("ocr_quality") is not None and d["ocr_quality"] < 0.5]
    report = (
        "### Interpelacje Rady m.st. Warszawy - raport przebiegu\n\n"
        "- dokumentow w bazie: %d (z odpowiedzia: %d)\n"
        "- nowych/pobranych w tym przebiegu: %d\n"
        "- slaby OCR (do kontroli): %d\n"
        "- model jezykowy: %s\n\n"
        % (len(documents), answered, len(refreshed_ids), len(weak), llm.provider() if use_llm else "wyłączony")
    ) + review.split("## Nierozpoznane")[0]
    print(report)
    summary_path = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary_path:
        with open(summary_path, "a", encoding="utf-8") as handle:
            handle.write(report)


def main() -> None:
    try:
        _main()
    except Exception:  # noqa: BLE001 - diagnostyka do repo; wyjatek propaguje dalej
        config.DATA_DIR.mkdir(parents=True, exist_ok=True)
        with open(config.DATA_DIR / "diag.log", "w", encoding="utf-8") as handle:
            handle.write(dt.datetime.now().isoformat() + " argv=" + " ".join(sys.argv) + "\n\n")
            traceback.print_exc(file=handle)
        raise


if __name__ == "__main__":
    main()
