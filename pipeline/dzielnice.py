"""Rady dzielnic: zbieranie metadanych z BIP i (pozniej) OCR wsadowy + build stron.

Zrodla: bip.warszawa.pl/web/<slug>/interpelacje-zapytania-szukaj (Liferay,
ten sam silnik wyszukiwarki co Rada m.st. Warszawy — patrz config/dzielnice.yml).

Dane trwale: data/dzielnice/<slug>.json (osobny plik na dzielnice; format
dokumentu jak w data/interpelacje.json, z polami z listy BIP: numer, data,
temat, radny, klub, status, url_bip; kolejne etapy dokładają pdf/OCR/geo).

Uzycie:
  python -m pipeline.dzielnice meta [--dzielnica SLUG] [--full] [--od RRRR-MM-DD]
  python -m pipeline.dzielnice plan
  python -m pipeline.dzielnice process --max-process 50 [--dzielnica SLUG]
  python -m pipeline.dzielnice build

Id dokumentu to slug z adresu BIP — numeracja w dzielnicach bywa restartowana
w trakcie kadencji (Bielany: XII 2025 nr 436, XII 2026 nr 406), wiec "typ-numer"
nie jest unikalny. Zbieranie idzie oknami dat (miesiace, z dzieleniem przy luce),
bo stronicowanie BIP po samej dacie jest niestabilne przy masowych publikacjach."""
import argparse
import contextlib
import datetime as dt
import json
import tempfile
from pathlib import Path
import re
import time

from . import config, fetch, http, kluby_dzielnice, radni_dzielnice, typografia

DZIELNICE_PATH = config.REPO_ROOT / "config" / "dzielnice.yml"
DATA_DIR = config.DATA_DIR / "dzielnice"


def load_dzielnice() -> list:
    """config/dzielnice.yml -> [{slug, nazwa}, ...] w kolejnosci z pliku."""
    import yaml
    with open(DZIELNICE_PATH, encoding="utf-8") as handle:
        raw = yaml.safe_load(handle) or {}
    return [{"slug": d["slug"], "nazwa": d["nazwa"]} for d in raw.get("dzielnice") or []]


def dzielnica_path(slug: str):
    return DATA_DIR / (slug + ".json")


_NAZWA_CACHE = None


def _nazwa_dla_slug(slug: str) -> str:
    global _NAZWA_CACHE
    if _NAZWA_CACHE is None:
        _NAZWA_CACHE = {d["slug"]: d["nazwa"] for d in load_dzielnice()}
    return _NAZWA_CACHE.get(slug, slug)


def load_documents(slug: str) -> list:
    """Wczytuje dokumenty i rekonstruuje pola derivowalne (id, url_bip,
    data_listy, dzielnica) — w pliku trzymane są tylko pola źródłowe."""
    path = dzielnica_path(slug)
    if not path.exists():
        return []
    with open(path, encoding="utf-8") as handle:
        documents = json.load(handle)
    nazwa = _nazwa_dla_slug(slug)
    for d in documents:
        d.setdefault("id", d.get("slug"))
        d.setdefault("data_listy", d.get("data"))
        d.setdefault("dzielnica", nazwa)
        d.setdefault("url_bip", "%s/web/%s/-/%s" % (config.BIP_BASE, slug, d.get("slug")))
    return documents


_REDUNDANT = ("id", "data_listy", "url_bip", "dzielnica")


def save_documents(slug: str, documents: list) -> None:
    """Zapis bez pól derivowalnych (id=slug, url_bip z adresu, data_listy=data,
    dzielnica z nazwy pliku) — mniejsze pliki. indent=0: jeden dokument na
    linię (plik daje się czytać stronami), bez spacji po separatorach."""
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    documents.sort(key=lambda d: (d.get("data") or "", d.get("numer") or 0), reverse=True)
    stripped = [{k: v for k, v in d.items() if k not in _REDUNDANT} for d in documents]
    path = dzielnica_path(slug)
    with tempfile.TemporaryDirectory(dir=DATA_DIR) as tmp:
        pending = Path(tmp) / path.name
        with open(pending, "w", encoding="utf-8", newline="\n") as handle:
            json.dump(stripped, handle, ensure_ascii=False, indent=0)
        pending.replace(path)


@contextlib.contextmanager
def source(slug: str):
    """Ustawia config.SEARCH_URL/DETAIL_PREFIX na dana dzielnice (proces zbiera
    dzielnice sekwencyjnie, wiec globaly config sa bezpieczne; automatyka miasta
    to osobny proces i nie importuje tego modulu)."""
    old_search, old_prefix = config.SEARCH_URL, config.DETAIL_PREFIX
    config.SEARCH_URL = "https://bip.warszawa.pl/web/%s/interpelacje-zapytania-szukaj" % slug
    config.DETAIL_PREFIX = "/web/%s/-/" % slug
    try:
        yield
    finally:
        config.SEARCH_URL, config.DETAIL_PREFIX = old_search, old_prefix


def _status(raw: str) -> str:
    raw = (raw or "").strip()
    if not raw:
        return ""
    if re.search(r"nie\s+udzielon", raw, re.I):
        return "nie udzielono"
    if re.search(r"udzielon", raw, re.I):
        return "udzielono"
    return raw.lower()


def parse_list_page_full(html: str, detail_prefix: str):
    """Jak fetch.parse_list_page, ale zachowuje wszystkie pola z listy BIP
    (temat, radny, klub, status, data udostepnienia) — lista sama w sobie daje
    pelne metadane, strony szczegolow potrzebne sa dopiero do PDF-ow/OCR."""
    total = None
    match = fetch._TOTAL_RE.search(html)
    if match:
        total = int(next(group for group in match.groups() if group))
    from bs4 import BeautifulSoup
    soup = BeautifulSoup(html, "html.parser")
    documents = []
    seen_on_page = set()
    for link in soup.select("li.search-entry-list-item a[href]"):
        path = link["href"].split("?")[0]
        if detail_prefix not in path:
            continue
        path = path[path.index(detail_prefix):]
        slug = path[len(detail_prefix):]
        fields = fetch._row_fields(link)
        types = fetch._TYPE_RE.findall(slug)
        number = re.sub(r"\D", "", fields.get("Numer", ""))
        if not number:
            numbers = fetch._SLUG_NUMBER_RE.findall(slug)
            number = numbers[-1] if numbers else ""
        if not number:
            continue
        typ = types[-1] if types else "interpelacja"
        # UWAGA: numeracja w dzielnicach bywa restartowana w trakcie kadencji
        # (np. Bielany: XII 2025 ma nr 436, XII 2026 nr 406), wiec "typ-numer"
        # NIE jest unikalny — id to slug z adresu BIP (unikalny per wpis).
        document = {
            "id": slug,
            "typ": typ,
            "numer": int(number),
            "data": fields.get("Data") or "",
            "data_listy": fields.get("Data") or "",
            "temat": fields.get("W sprawie") or "",
            "radny": fields.get("Radny/a") or fields.get("Radny") or "",
            "klub": fields.get("Klub") or "",
            "status": _status(fields.get("Odpowiedź") or fields.get("Odpowiedz") or ""),
            "data_udostepnienia": fields.get("Data udostępnienia") or "",
            "slug": slug,
            "url_bip": config.BIP_BASE + path,
        }
        if document["id"] in seen_on_page:
            continue
        seen_on_page.add(document["id"])
        documents.append(document)
    return total, documents


def _month_windows(start: dt.date, end: dt.date) -> list:
    """Okna kalendarzowe (miesiące) [start, end]; sąsiadujące okna zachodzą na
    siebie o jeden dzień (granica bywa wyłączna w BIP, a deduplikacja po id
    załatwia powtórki)."""
    windows = []
    cur = start.replace(day=1)
    while cur <= end:
        nxt = (cur.replace(day=28) + dt.timedelta(days=7)).replace(day=1)
        windows.append((cur.isoformat(), min(nxt, end).isoformat()))
        cur = nxt
    return windows


def _split_window(dfrom: str, dto: str, parts: int = 4) -> list:
    """Podział okna na ~równe części z jednodniowym zakładem na granicach."""
    a, b = dt.date.fromisoformat(dfrom), dt.date.fromisoformat(dto)
    step = max(1, ((b - a).days + 1) // parts)
    out, cur = [], a
    while cur <= b:
        w_end = min(cur + dt.timedelta(days=step), b)  # +1 dzień zakładu
        out.append((cur.isoformat(), w_end.isoformat()))
        cur = w_end  # następna część zaczyna się w dniu zakładu
        if w_end >= b:
            break
    return out


def _fetch_window(portlet: str, nazwa: str, documents: dict, dfrom: str, dto: str,
                  max_pages: int = 60) -> tuple:
    """Pobiera jedno okno dat. Zwraca (total, ids_w_oknie).

    Stronicowanie BIP jest niestabilne (sortowanie po samej dacie przy masowych
    datach publikacji przesuwa okna między żądaniami), więc pobieramy strony
    z zapasem (expected+5) i przerywamy dopiero gdy okno jest kompletne
    (len(seen) >= total) albo zapas się wyczerpie."""
    seen = set()
    page, empty, total = 1, 0, None
    while page <= max_pages:
        url = fetch.list_page_url(portlet, page)
        url += "&%s_fromDate=%s&%s_toDate=%s" % (portlet, dfrom, portlet, dto)
        html = http.get_text(url)
        total, docs = parse_list_page_full(html, config.DETAIL_PREFIX)
        if not docs:
            empty += 1
            if empty >= 2:
                break
            time.sleep(3)
            continue
        empty = 0
        now = dt.datetime.now().isoformat(timespec="seconds")
        for document in docs:
            seen.add(document["id"])
            if document["id"] not in documents:
                document["dzielnica"] = nazwa
                document["updated"] = now
                documents[document["id"]] = document
        if total is not None and len(seen) >= total:
            break
        expected = -(-total // 10) if total else page
        if page >= expected + 5:
            break
        page += 1
    return total, seen


def _collect_window(portlet: str, nazwa: str, documents: dict, dfrom: str, dto: str,
                    depth: int = 0) -> None:
    """Okno dat z automatycznym dzieleniem przy luce w pokryciu."""
    total, seen = _fetch_window(portlet, nazwa, documents, dfrom, dto)
    gap = (total or 0) - len(seen)
    if total and gap > max(5, int(0.10 * total)) and depth < 3 and dfrom != dto:
        print("    ! %s: okno %s..%s luka %d/%d — dzielę" % (
            nazwa, dfrom, dto, gap, total), flush=True)
        for f, t in _split_window(dfrom, dto):
            if f == t and depth >= 2:
                _fetch_window(portlet, nazwa, documents, f, t)
            else:
                _collect_window(portlet, nazwa, documents, f, t, depth + 1)


def collect_meta(slug: str, nazwa: str, *, full: bool = False, od: str = None,
                 max_pages: int = 400) -> int:
    """Zbiera metadane z list BIP w oknach dat (od `od` albo od początku kadencji
    do dziś). Scalanie po id: ponowne uruchomienie uzupełnia luki, nie dubluje.
    --full czyści bazę dzielnicy przed zbieraniem."""
    if full:
        documents = {}
    else:
        documents = {d["id"]: d for d in load_documents(slug)}
    start = dt.date.fromisoformat(od) if od else dt.date(2024, 1, 1)
    end = dt.date.today()
    with source(slug):
        portlet = fetch.discover_portlet()
        before = len(documents)
        for dfrom, dto in _month_windows(start, end):
            _collect_window(portlet, nazwa, documents, dfrom, dto)
            save_documents(slug, list(documents.values()))
        save_documents(slug, list(documents.values()))
    print("  %s: +%d nowych, razem %d" % (nazwa, len(documents) - before, len(documents)), flush=True)
    return len(documents)


def cmd_meta(args) -> None:
    dzielnice = load_dzielnice()
    if args.dzielnica:
        dzielnice = [d for d in dzielnice if d["slug"] == args.dzielnica]
        if not dzielnice:
            raise SystemExit("Nieznana dzielnica: %s" % args.dzielnica)
    for d in dzielnice:
        try:
            collect_meta(d["slug"], d["nazwa"], full=args.full, od=args.od)
        except Exception as error:
            print("  %s: BLAD %s" % (d["nazwa"], str(error)[:300]), flush=True)
        time.sleep(2)


def cmd_plan(args) -> None:
    """Liczby pism, nie załączników. Kolejki mogą się pokrywać."""
    totals = [0, 0, 0, 0]
    deferred = 0
    for d in load_dzielnice():
        documents = load_documents(d["slug"])
        deferred += sum(_deferred(x) for x in documents)
        counts = [len(documents)] + [sum(bool(_pending(x, mode)) for x in documents)
                                      for mode in ("local", "review", "enrich")]
        totals = [a + b for a, b in zip(totals, counts)]
        print("%-16s pism: %5d  lokalnie: %5d  weryfikacja: %5d  model: %5d" %
              (d["nazwa"], *counts))
    print("Odłożone do ponownego sprawdzenia BIP: %d" % deferred)
    print("RAZEM pism: %d, lokalnie: %d, weryfikacja: %d, model: %d" % tuple(totals))


def _year_stats(documents: list) -> dict:
    """{rok: [razem, z_ocr]} dla listy dokumentow."""
    stats = {}
    for d in documents:
        year = (d.get("data") or "?")[:4]
        slot = stats.setdefault(year, [0, 0])
        slot[0] += 1
        if d.get("tresc"):
            slot[1] += 1
    return stats


def cmd_harmonogram(args) -> None:
    """Stan obu rad wg lat + ETA przy zadanym tempie (pism/miesiac)."""
    temp = args.temp or 850
    print("Tempo zalozone: %d pism/miesiac (budzet ~%.0f EUR/mies. przy 2,3 centa/pismo)" % (
        temp, temp * 0.023))
    print()
    # miasto
    city_path = config.DATA_DIR / "interpelacje.json"
    city = json.load(open(city_path, encoding="utf-8")) if city_path.exists() else []
    city_stats = _year_stats(city)
    print("MIASTO (Rada m.st. Warszawy) — zakres od: %s" % config.date_from())
    _print_stats(city_stats, temp)
    print()
    # dzielnice
    dist_stats = {}
    for d in load_dzielnice():
        for year, (razem, z_ocr) in _year_stats(load_documents(d["slug"])).items():
            slot = dist_stats.setdefault(year, [0, 0])
            slot[0] += razem
            slot[1] += z_ocr
    print("DZIELNICE (18 rad)")
    _print_stats(dist_stats, temp)
    print()
    razem_todo = sum(r - o for r, o in list(city_stats.values()) + list(dist_stats.values()))
    print("RAZEM do przetworzenia: %d pism -> ~%.1f miesiecy przy %d/mies."
          % (razem_todo, razem_todo / temp, temp))


def _print_stats(stats: dict, temp: int) -> None:
    todo_sum = 0
    for year in sorted(stats):
        razem, z_ocr = stats[year]
        todo = razem - z_ocr
        todo_sum += todo
        print("  %s: %5d pism, z OCR: %5d, do zrobienia: %5d%s" % (
            year, razem, z_ocr, todo,
            "" if not todo else "  (%.1f mies.)" % (todo / temp)))
    print("  RAZEM do zrobienia: %d (%.1f mies.)" % (todo_sum, todo_sum / temp))


def _district_prompt(base: str) -> str:
    """Prompt streszczen miastowy -> wersja dla rad dzielnic."""
    return (base
            .replace("radnych Rady m.st. Warszawy", "radnych rady dzielnicy")
            .replace("Radna m.st. Warszawy", "Radna dzielnicy")
            .replace("Prezydent m.st. Warszawy lub urzad", "Zarzad dzielnicy (Burmistrz) lub urzad")
            .replace("co odpowiada Prezydent", "co odpowiada Zarzad dzielnicy"))


# (rodzaj załącznika, pole tekstu, prefiks metadanych)
ATTACHMENTS = (("pismo", "tresc", "ocr"), ("odpowiedz", "tresc_odpowiedzi", "ocr_odpowiedz"))


class MissingAttachment(RuntimeError):
    """Strona BIP nie zawiera obsługiwanego załącznika."""


def _deferred(doc):
    return (doc.get("ocr_retry_after") or "") > dt.date.today().isoformat()


def reviewable_pdf(doc, kind):
    from .parse import is_supplement
    url = doc.get("pdf_" + kind + "_url")
    name = doc.get("pdf_" + kind + "_nazwa") or (url or "").split("?")[0]
    return url if not is_supplement(name) else None


def _pending(doc, mode):
    if mode == "local" and _deferred(doc):
        return False
    if mode == "enrich":
        if not doc.get("tresc") or doc.get("ocr_odpowiedz_review"):
            return False
        return (not doc.get("podsumowanie_pismo") or
                (doc.get("tresc_odpowiedzi") and not doc.get("podsumowanie_odpowiedz")) or
                (doc.get("lokalizacja_status") != "reczna" and
                 doc.get("lok_wzmianki_zrodlo") != "llm"))
    for kind, field, prefix in ATTACHMENTS:
        if doc.get(field):
            continue
        if kind == "odpowiedz" and doc.get("status") != "udzielono":
            continue
        if mode == "review" and not reviewable_pdf(doc, kind):
            continue
        if bool(doc.get(prefix + "_review")) == (mode == "review"):
            return True
    return False


def _details(doc):
    from . import parse
    fields = parse.parse_detail(http.get_text(doc["url_bip"]), doc["url_bip"], district=True)
    for key, value in fields.items():
        if value and (not doc.get(key) or key.startswith(("pdf_", "docx_"))):
            doc[key] = value


def _read_attachments(doc, mode):
    from . import ocr
    if mode == "local" and any(
        not doc.get(field) and not doc.get(prefix + "_review")
        and (kind == "pismo" or doc.get("status") == "udzielono")
        and not doc.get("pdf_" + kind + "_url") and not doc.get("docx_" + kind + "_url")
        for kind, field, prefix in ATTACHMENTS
    ):
        _details(doc)
    if not doc.get("radni"):
        doc["radni"] = [r for r in re.split(r",\s*", doc.get("radny") or "") if r] or None
    for kind, field, prefix in ATTACHMENTS:
        pdf = doc.get("pdf_" + kind + "_url")
        flag = prefix + "_review"
        docx = doc.get("docx_" + kind + "_url")
        if not (pdf or docx) or doc.get(field) or (kind == "odpowiedz" and doc.get("status") != "udzielono"):
            continue
        if mode == "review":
            if not reviewable_pdf(doc, kind) or not doc.get(flag):
                continue
            text = ocr._ocr_mistral(pdf)
            if not text.strip():
                raise RuntimeError("Pusty wynik Mistral OCR")
            engine, quality = "mistral-ocr", ocr.ocr_quality(text)
        else:
            if doc.get(flag):
                continue
            if pdf:
                text, engine, quality = ocr.document_text(pdf, docx, local_only=True)
            else:
                urls = doc.get("docx_" + kind + "_urls") or [docx]
                parts = [ocr.text_from_docx(url)[0].strip() for url in urls]
                if not all(parts):
                    raise RuntimeError("Pusty DOCX: " + kind)
                text = "\n\n".join(parts)
                engine, quality = "docx", ocr.ocr_quality(text)
        doc[prefix + "_engine"] = engine
        doc[prefix + "_quality"] = quality
        if engine == "tesseract" and ocr.needs_review(text):
            doc[flag] = True
            print("  ? %s %s: do weryfikacji" % (doc["id"], kind))
        else:
            doc[field] = text
            doc.pop(flag, None)


def _process_one(document, gaz, mode):
    from . import geo, summarize
    enrich = mode == "enrich"
    if enrich:
        if not document.get("podsumowanie_pismo") or (
                document.get("tresc_odpowiedzi") and not document.get("podsumowanie_odpowiedz")):
            summarize.summarize(document)
    else:
        _read_attachments(document, mode)
    if document.get("tresc") and gaz is not None and document.get("lok_wzmianki_zrodlo") != "llm":
        geo.locate(document, gaz, use_llm=enrich)
    document["updated"] = dt.datetime.now().isoformat(timespec="seconds")


def cmd_process(args) -> None:
    from . import gazetteer, geo, llm, ocr, summarize
    mode = args.mode
    if args.max_process is not None and args.max_process < 1:
        raise SystemExit("--max-process musi być dodatni")
    if mode == "local":
        ocr.check_local()
    elif args.max_process is None:
        raise SystemExit("Podaj jawny limit --max-process dla etapu API")
    elif mode == "review" and not ocr.mistral_available():
        raise SystemExit("Brak MISTRAL_API_KEY")
    elif mode == "enrich" and not llm.available():
        raise SystemExit("Brak konfiguracji modelu językowego")
    gaz_data = gazetteer.load(refresh_if_stale=False)
    gaz = geo.Gazetteer(gaz_data, geo.load_places_cfg()) if gaz_data else None
    if gaz is None and mode == "enrich":
        raise SystemExit("Brak data/geo/gazetteer.json.gz (slownik OSM miasta).")
    if gaz is None:
        print("Brak słownika OSM, zapisuję sam tekst.")
    dzielnice = load_dzielnice()
    if args.dzielnica:
        dzielnice = [d for d in dzielnice if d["slug"] == args.dzielnica]
        if not dzielnice:
            raise SystemExit("Nieznana dzielnica: %s" % args.dzielnica)
    queue = []  # najpierw nowe, potem ponowienia
    for d in dzielnice:
        for doc in load_documents(d["slug"]):
            data = doc.get("data") or ""
            if not _pending(doc, mode):
                continue
            if args.since and data < args.since:
                continue
            if args.do and data > args.do:
                continue
            # Nie blokuj całej partii stale uszkodzonym linkiem z BIP.
            retries = doc.get("ocr_retries", 0) if mode == "local" else 0
            queue.append((-retries, data, doc["id"], d["slug"]))
    queue.sort(reverse=True)
    limit = args.max_process if args.max_process is not None else 50
    chosen = queue[:limit]
    print("Partia: %d z %d czekajacych (limit %d)" % (len(chosen), len(queue), limit), flush=True)
    original_prompt = summarize.PROMPT
    summarize.PROMPT = _district_prompt(original_prompt)
    done = 0
    try:
        current_slug, documents, index = None, [], {}
        for _, _data, doc_id, slug in chosen:
            if slug != current_slug:
                current_slug = slug
                documents = load_documents(slug)
                index = {d["id"]: d for d in documents}
            document = index[doc_id]
            try:
                _process_one(document, gaz, mode)
                if mode == "local":
                    if _pending(document, mode):
                        missing = [kind for kind, field, prefix in ATTACHMENTS
                                   if not document.get(field) and not document.get(prefix + "_review")
                                   and (kind == "pismo" or document.get("status") == "udzielono")]
                        raise MissingAttachment("Brak PDF/DOCX w BIP: " + ", ".join(missing))
                    document.pop("ocr_retry_after", None)
                    document.pop("ocr_retries", None)
                done += 1
                print("  + %s %s" % (doc_id, (document.get("temat") or "")[:70]), flush=True)
            except Exception as error:
                if mode != "local":
                    raise
                if isinstance(error, MissingAttachment) or str(error).startswith(("HTTP 404 ", "BIP HTTP 404")):
                    document["ocr_retry_after"] = (dt.date.today() + dt.timedelta(days=1)).isoformat()
                document["ocr_retries"] = document.get("ocr_retries", 0) + 1
                print("  ! %s: %s" % (doc_id, str(error)[:200]), flush=True)
            finally:
                save_documents(slug, documents)
    finally:
        summarize.PROMPT = original_prompt
    print("Przetworzono %d pism." % done, flush=True)
    if done < len(chosen):
        raise SystemExit("Część pism pozostała do ponowienia")


def _version() -> str:
    """Skrót plików strony i danych dzielnic (cache-buster)."""
    import hashlib
    digest = hashlib.sha1()
    for name in ("dzielnice.js", "dzielnica-mapa.js", "dzielnice-mapa.js", "mapa.css"):
        path = config.STATIC_DIR / name
        if path.exists():
            digest.update(path.read_bytes())
    for d in load_dzielnice():
        path = dzielnica_path(d["slug"])
        if path.exists():
            digest.update(path.read_bytes())
    return digest.hexdigest()[:10]


def _payload(nazwa: str, slug: str, documents: list, gaz=None) -> dict:
    from . import geo
    skroty = radni_dzielnice.skroty_klubow()
    meta = {p["nazwa"]: skroty.get(p["klub"], "")
            for p in radni_dzielnice.load_radni().get(slug) or []}
    meta = {k: v for k, v in meta.items() if v}
    docs = []
    for d in documents:
        locations = d.get("lokalizacje") or []
        if gaz and locations:
            locations = geo.verified_points(d, locations, gaz)
        points = [[p["lat"], p["lon"]] for p in locations if p.get("lat") is not None]
        radni, leftover = radni_dzielnice.parse_radny((d.get("radny") or "").strip(), slug)
        record = {
            "id": d.get("id"), "typ": d.get("typ"), "numer": d.get("numer"),
            "data": d.get("data"), "temat": d.get("temat"),
            "radni": radni + leftover or None,
            "klub": kluby_dzielnice.canonical(d.get("klub")), "status": d.get("status"), "url": d.get("url_bip"),
            "pyt": d.get("podsumowanie_pismo"), "odp": d.get("podsumowanie_odpowiedz") or None,
            "pts": points,
        }
        docs.append({k: v for k, v in record.items() if v not in (None, "", [])} | {"pts": points})
    return {
        "dzielnica": nazwa,
        "slug": slug,
        "stan": max((d.get("updated") or "") for d in documents) if documents else None,
        "radni_meta": meta,
        "dokumenty": docs,
    }


def build(env, gaz_data=None) -> None:
    """docs/dzielnice.html (index) + docs/dzielnice/<slug>/ (przeglądarka + dane.json).
    Wywoływane z build.build_site; bez config/dzielnice.yml lub danych — robi minimalny index.
    gaz_data (gazetteer) daje granica.geojson per dzielnica; bez niego strony dzialaja bez granicy."""
    if not DZIELNICE_PATH.exists():
        return
    from . import build as city_build, geo
    gaz = geo.Gazetteer(gaz_data) if gaz_data else None
    site = config.load_site()
    strona = (site.get("adres") or "").rstrip("/")
    wersja = _version()
    entries = []
    for d in load_dzielnice():
        documents = load_documents(d["slug"])
        entries.append({"slug": d["slug"], "nazwa": d["nazwa"],
                        "count": len(documents), "documents": documents})
    html = env.get_template("dzielnice.html").render(
        dzielnice=[{k: x[k] for k in ("slug", "nazwa", "count")} for x in entries],
        strona=strona, wersja=wersja)
    (config.SITE_DIR / "dzielnice.html").write_text(typografia.html(html), encoding="utf-8")
    built = 0
    for x in entries:
        if not x["count"]:
            continue
        out = config.SITE_DIR / "dzielnice" / x["slug"]
        out.mkdir(parents=True, exist_ok=True)
        if gaz_data:
            granica = city_build.district_geojson(gaz_data, x["nazwa"])
            if granica["features"]:
                with open(out / "granica.geojson", "w", encoding="utf-8", newline="\n") as handle:
                    json.dump(granica, handle, ensure_ascii=False, separators=(",", ":"))
        with open(out / "dane.json", "w", encoding="utf-8", newline="\n") as handle:
            json.dump(_payload(x["nazwa"], x["slug"], x["documents"], gaz),
                      handle, ensure_ascii=False, indent=0)
        html = env.get_template("dzielnica.html").render(
            nazwa=x["nazwa"], slug=x["slug"], strona=strona, wersja=wersja)
        (out / "index.html").write_text(typografia.html(html), encoding="utf-8")
        built += 1
    for name in ("dzielnice.js", "dzielnica-mapa.js", "dzielnice-mapa.js", "mapa.css"):
        src = config.STATIC_DIR / name
        if src.exists():
            (config.SITE_DIR / name).write_bytes(src.read_bytes())
    print("dzielnice: index + %d stron (%d pism)" % (
        built, sum(x["count"] for x in entries)), flush=True)


def cmd_build(args) -> None:
    from . import build as city_build
    from . import gazetteer
    build(city_build._env(), gazetteer.load(refresh_if_stale=False))


def main(argv=None) -> None:
    parser = argparse.ArgumentParser(description="Interpelacje rad dzielnic (BIP)")
    sub = parser.add_subparsers(dest="command", required=True)

    p_meta = sub.add_parser("meta", help="zbieranie metadanych z list BIP (okna dat)")
    p_meta.add_argument("--dzielnica", help="tylko jedna dzielnica (slug)")
    p_meta.add_argument("--full", action="store_true", help="wyczysc baze dzielnicy przed zbieraniem")
    p_meta.add_argument("--od", help="zbieraj tylko od daty RRRR-MM-DD (domyslnie cala kadencja)")
    p_meta.set_defaults(func=cmd_meta)

    p_plan = sub.add_parser("plan", help="ile pism czeka na OCR")
    p_plan.set_defaults(func=cmd_plan)

    p_build = sub.add_parser("build", help="przebudowa stron dzielnic w docs/")
    p_build.set_defaults(func=cmd_build)

    p_process = sub.add_parser("process", help="lokalny OCR lub jawny etap API")
    p_process.add_argument("--mode", choices=("local", "review", "enrich"), default="local",
                           help="local: bez API, review: tylko słabe skany, enrich: streszczenia i miejsca")
    p_process.add_argument("--max-process", type=int, default=None,
                           help="najwyzej tyle pism w partii (najnowsze najpierw; domyslnie 50)")
    p_process.add_argument("--dzielnica", help="tylko jedna dzielnica (slug)")
    p_process.add_argument("--since", help="tylko pisma od daty RRRR-MM-DD")
    p_process.add_argument("--do", help="tylko pisma do daty RRRR-MM-DD (wlacznie)")
    p_process.set_defaults(func=cmd_process)

    p_harm = sub.add_parser("harmonogram", help="stan obu rad wg lat + ETA przy zadanym tempie")
    p_harm.add_argument("--temp", type=int, default=None, help="zalozona liczba pism na miesiac")
    p_harm.set_defaults(func=cmd_harmonogram)

    args = parser.parse_args(argv)
    config.load_secrets()
    args.func(args)


if __name__ == "__main__":
    main()
