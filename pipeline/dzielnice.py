"""Rady dzielnic: zbieranie metadanych z BIP i (pozniej) OCR wsadowy + build stron.

Zrodla: bip.warszawa.pl/web/<slug>/interpelacje-zapytania-szukaj (Liferay,
ten sam silnik wyszukiwarki co Rada m.st. Warszawy — patrz config/dzielnice.yml).

Dane trwale: data/dzielnice/<slug>.json (osobny plik na dzielnice; format
dokumentu jak w data/interpelacje.json, z polami z listy BIP: numer, data,
temat, radny, klub, status, url_bip; kolejne etapy dokładają pdf/OCR/geo).

Uzycie:
  python -m pipeline.dzielnice meta [--dzielnica SLUG] [--full]
  python -m pipeline.dzielnice plan
  python -m pipeline.dzielnice process --max-process 50 [--dzielnica SLUG]
  python -m pipeline.dzielnice build
"""
import argparse
import contextlib
import datetime as dt
import json
import re
import time

from . import config, fetch, http, typografia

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


def load_documents(slug: str) -> list:
    path = dzielnica_path(slug)
    if not path.exists():
        return []
    with open(path, encoding="utf-8") as handle:
        return json.load(handle)


def save_documents(slug: str, documents: list) -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    documents.sort(key=lambda d: (d.get("data") or "", d.get("numer") or 0), reverse=True)
    with open(dzielnica_path(slug), "w", encoding="utf-8") as handle:
        json.dump(documents, handle, ensure_ascii=False, indent=1)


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
        document = {
            "id": "%s-%s" % (typ, number),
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


def collect_meta(slug: str, nazwa: str, *, full: bool = False, max_pages: int = 400) -> int:
    """Zbiera metadane z list BIP (strony wynikow, najnowsze najpierw).
    Inkrementalnie: konczy, gdy strona nie daje nowych pism; --full skanuje wszystko."""
    existing = {} if full else {d["id"]: d for d in load_documents(slug)}
    documents = dict(existing)
    with source(slug):
        portlet = fetch.discover_portlet()
        page, new_count = 1, 0
        while page <= max_pages:
            html = http.get_text(fetch.list_page_url(portlet, page))
            total, fresh_docs = parse_list_page_full(html, config.DETAIL_PREFIX)
            fresh = [d for d in fresh_docs if d["id"] not in documents]
            if page == 1:
                print("  %s: BIP podaje %s pism w kadencji (w bazie: %d)" % (
                    nazwa, "?" if total is None else total, len(documents)), flush=True)
            if not fresh:
                break
            now = dt.datetime.now().isoformat(timespec="seconds")
            for document in fresh:
                document["dzielnica"] = nazwa
                document["updated"] = now
                documents[document["id"]] = document
            new_count += len(fresh)
            save_documents(slug, list(documents.values()))
            if total is not None and len(documents) >= total:
                break
            page += 1
        save_documents(slug, list(documents.values()))
    print("  %s: +%d nowych, razem %d" % (nazwa, new_count, len(documents)), flush=True)
    return len(documents)


def cmd_meta(args) -> None:
    dzielnice = load_dzielnice()
    if args.dzielnica:
        dzielnice = [d for d in dzielnice if d["slug"] == args.dzielnica]
        if not dzielnice:
            raise SystemExit("Nieznana dzielnica: %s" % args.dzielnica)
    for d in dzielnice:
        try:
            collect_meta(d["slug"], d["nazwa"], full=args.full, max_pages=args.max_pages)
        except Exception as error:
            print("  %s: BLAD %s" % (d["nazwa"], str(error)[:300]), flush=True)
        time.sleep(2)


def cmd_plan(args) -> None:
    """Ile pism czeka na etapy platne (strona szczegolow + OCR + model)."""
    total_docs = total_todo = 0
    for d in load_dzielnice():
        documents = load_documents(d["slug"])
        todo = [x for x in documents if not x.get("tresc")]
        total_docs += len(documents)
        total_todo += len(todo)
        print("%-16s pism: %5d  do OCR: %5d" % (d["nazwa"], len(documents), len(todo)))
    print("RAZEM pism: %d, do OCR: %d" % (total_docs, total_todo))


def _district_prompt(base: str) -> str:
    """Prompt streszczen miastowy -> wersja dla rad dzielnic."""
    return (base
            .replace("radnych Rady m.st. Warszawy", "radnych rady dzielnicy")
            .replace("Radna m.st. Warszawy", "Radna dzielnicy")
            .replace("Prezydent m.st. Warszawy lub urzad", "Zarzad dzielnicy (Burmistrz) lub urzad")
            .replace("co odpowiada Prezydent", "co odpowiada Zarzad dzielnicy"))


def _process_one(document: dict, gaz) -> None:
    """Jedno pismo: strona szczegolow (PDF) -> OCR -> streszczenie -> miejsca."""
    from . import geo, http, ocr, parse, summarize
    if not document.get("pdf_pismo_url"):
        try:
            html = http.get_text(document["url_bip"])
            fields = parse.parse_detail(html, document["url_bip"])
            for key, value in fields.items():
                if value is not None:
                    document[key] = value
        except Exception as error:
            print("  ! szczegoly %s: %s" % (document["id"], str(error)[:120]), flush=True)
    if not document.get("radni"):
        document["radni"] = [r for r in re.split(r",\s*", document.get("radny") or "") if r] or None
    if document.get("pdf_pismo_url") and not document.get("tresc"):
        try:
            text, engine, quality = ocr.document_text(document["pdf_pismo_url"],
                                                      document.get("docx_pismo_url"))
            if text:
                document["tresc"] = text
                document["ocr_engine"] = engine
                document["ocr_quality"] = quality
        except RuntimeError as error:
            print("  ! OCR pisma %s: %s" % (document["id"], str(error)[:120]), flush=True)
    if (document.get("status") == "udzielono" and document.get("pdf_odpowiedz_url")
            and not document.get("tresc_odpowiedzi")):
        try:
            text, engine, quality = ocr.document_text(document["pdf_odpowiedz_url"],
                                                      document.get("docx_odpowiedz_url"))
            if text:
                document["tresc_odpowiedzi"] = text
                document["ocr_odpowiedz_engine"] = engine
                document["ocr_odpowiedz_quality"] = quality
        except RuntimeError as error:
            print("  ! OCR odpowiedzi %s: %s" % (document["id"], str(error)[:120]), flush=True)
    if document.get("tresc") and not document.get("podsumowanie_pismo"):
        summarize.summarize(document)
    if document.get("tresc") and gaz is not None and document.get("lok_wzmianki_zrodlo") != "llm":
        try:
            geo.locate(document, gaz, use_llm=True)
        except Exception as error:
            print("  ! geo %s: %s" % (document["id"], str(error)[:120]), flush=True)
    document["updated"] = dt.datetime.now().isoformat(timespec="seconds")
    print("  + %s %s" % (document["id"], (document.get("temat") or "")[:70]), flush=True)


def cmd_process(args) -> None:
    """Platna partia (OCR + model), najnowsze pisma najpierw; wymaga MISTRAL_API_KEY."""
    from . import gazetteer, geo, llm, summarize
    if not llm.available():
        raise SystemExit("Brak klucza Mistral API — utworz secrets.env z linia "
                         "MISTRAL_API_KEY=... (patrz README) albo ustaw zmienna srodowiskowa.")
    gaz_data = gazetteer.load(refresh_if_stale=False)
    gaz = geo.Gazetteer(gaz_data, geo.load_places_cfg()) if gaz_data else None
    if gaz is None:
        raise SystemExit("Brak data/geo/gazetteer.json.gz (slownik OSM miasta).")
    dzielnice = load_dzielnice()
    if args.dzielnica:
        dzielnice = [d for d in dzielnice if d["slug"] == args.dzielnica]
        if not dzielnice:
            raise SystemExit("Nieznana dzielnica: %s" % args.dzielnica)
    queue = []  # (data, id, slug) — najnowsze najpierw
    for d in dzielnice:
        for doc in load_documents(d["slug"]):
            if not doc.get("tresc") and (not args.since or (doc.get("data") or "") >= args.since):
                queue.append((doc.get("data") or "", doc["id"], d["slug"]))
    queue.sort(reverse=True)
    limit = args.max_process if args.max_process is not None else 50
    chosen = queue[:limit]
    print("Partia: %d z %d czekajacych (limit %d)" % (len(chosen), len(queue), limit), flush=True)
    original_prompt = summarize.PROMPT
    summarize.PROMPT = _district_prompt(original_prompt)
    done = 0
    try:
        current_slug, documents, index = None, [], {}
        for _data, doc_id, slug in chosen:
            if slug != current_slug:
                if current_slug is not None:
                    save_documents(current_slug, documents)
                current_slug = slug
                documents = load_documents(slug)
                index = {d["id"]: d for d in documents}
            document = index.get(doc_id)
            if document is None:
                continue
            _process_one(document, gaz)
            done += 1
            if done % 10 == 0:
                save_documents(current_slug, documents)
        if current_slug is not None:
            save_documents(current_slug, documents)
    finally:
        summarize.PROMPT = original_prompt
    print("Przetworzono %d pism." % done, flush=True)


def _version() -> str:
    """Skrót plików strony i danych dzielnic (cache-buster)."""
    import hashlib
    digest = hashlib.sha1()
    for name in ("dzielnice.js", "mapa.css"):
        path = config.STATIC_DIR / name
        if path.exists():
            digest.update(path.read_bytes())
    for d in load_dzielnice():
        path = dzielnica_path(d["slug"])
        if path.exists():
            digest.update(path.read_bytes())
    return digest.hexdigest()[:10]


def _payload(nazwa: str, slug: str, documents: list) -> dict:
    docs = []
    for d in documents:
        points = [[p["lat"], p["lon"]] for p in d.get("lokalizacje") or [] if p.get("lat") is not None]
        record = {
            "id": d.get("id"), "typ": d.get("typ"), "numer": d.get("numer"),
            "data": d.get("data"), "temat": d.get("temat"), "radny": d.get("radny"),
            "klub": d.get("klub"), "status": d.get("status"), "url": d.get("url_bip"),
            "pyt": d.get("podsumowanie_pismo"), "odp": d.get("podsumowanie_odpowiedz") or None,
            "pts": points,
        }
        docs.append({k: v for k, v in record.items() if v not in (None, "", [])} | {"pts": points})
    return {
        "dzielnica": nazwa,
        "slug": slug,
        "stan": max((d.get("updated") or "") for d in documents) if documents else None,
        "dokumenty": docs,
    }


def build(env) -> None:
    """docs/dzielnice.html (index) + docs/dzielnice/<slug>/ (przeglądarka + dane.json).
    Wywoływane z build.build_site; bez config/dzielnice.yml lub danych — robi minimalny index."""
    if not DZIELNICE_PATH.exists():
        return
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
        with open(out / "dane.json", "w", encoding="utf-8") as handle:
            json.dump(_payload(x["nazwa"], x["slug"], x["documents"]),
                      handle, ensure_ascii=False, separators=(",", ":"))
        html = env.get_template("dzielnica.html").render(
            nazwa=x["nazwa"], slug=x["slug"], strona=strona, wersja=wersja)
        (out / "index.html").write_text(typografia.html(html), encoding="utf-8")
        built += 1
    src = config.STATIC_DIR / "dzielnice.js"
    if src.exists():
        (config.SITE_DIR / "dzielnice.js").write_bytes(src.read_bytes())
    print("dzielnice: index + %d stron (%d pism)" % (
        built, sum(x["count"] for x in entries)), flush=True)


def cmd_build(args) -> None:
    from . import build as city_build
    build(city_build._env())


def main(argv=None) -> None:
    parser = argparse.ArgumentParser(description="Interpelacje rad dzielnic (BIP)")
    sub = parser.add_subparsers(dest="command", required=True)

    p_meta = sub.add_parser("meta", help="zbieranie metadanych z list BIP")
    p_meta.add_argument("--dzielnica", help="tylko jedna dzielnica (slug)")
    p_meta.add_argument("--full", action="store_true", help="pelny reskan (nadpisuje baze)")
    p_meta.add_argument("--max-pages", type=int, default=400)
    p_meta.set_defaults(func=cmd_meta)

    p_plan = sub.add_parser("plan", help="ile pism czeka na OCR")
    p_plan.set_defaults(func=cmd_plan)

    p_build = sub.add_parser("build", help="przebudowa stron dzielnic w docs/")
    p_build.set_defaults(func=cmd_build)

    p_process = sub.add_parser("process", help="platna partia: OCR + model (wymaga MISTRAL_API_KEY)")
    p_process.add_argument("--max-process", type=int, default=None,
                           help="najwyzej tyle pism w partii (najnowsze najpierw; domyslnie 50)")
    p_process.add_argument("--dzielnica", help="tylko jedna dzielnica (slug)")
    p_process.add_argument("--since", help="tylko pisma od daty RRRR-MM-DD")
    p_process.set_defaults(func=cmd_process)

    args = parser.parse_args(argv)
    config.load_secrets()
    args.func(args)


if __name__ == "__main__":
    main()
