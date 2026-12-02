"""Pobieranie listy interpelacji i zapytań radnych Rady m.st. Warszawy z wyszukiwarki BIP (Liferay).

Lista wyników podaje przy każdym piśmie numer, datę i temat, więc zakres dat
(config/zakres.yml) ograniczamy już tutaj - bez pobierania stron szczegółów starszych pism.
"""
import re

from bs4 import BeautifulSoup

from . import config, http

_PORTLET_RE = re.compile(r"(_web_content_search_portlet_INSTANCE_[0-9A-Za-z]+)")
_TOTAL_RE = re.compile(r"Poka&#379; wyniki \((\d+)\)|Poka&#380; wyniki \((\d+)\)|Pokaż wyniki \((\d+)\)")
# typ pisma z adresu strony; adresy bywają zepsute ("...interpelacjakowalczyk-...-nr-1319-nr-1317-duplikuj-1"),
# dlatego numer bierzemy z pola "Numer" na liście, a z adresu tylko ostatni typ
_TYPE_RE = re.compile(r"(interpelacja|zapytanie|wniosek)")
_SLUG_NUMBER_RE = re.compile(r"-nr-(\d+)")


def discover_portlet() -> str:
    html = http.get_text(config.SEARCH_URL)
    match = _PORTLET_RE.search(html)
    if not match:
        raise RuntimeError("Nie znaleziono portletu wyszukiwarki na stronie BIP - zmiana layoutu? HTML: " + html[:300])
    return match.group(1)


def list_page_url(portlet: str, page: int, *, order: str = "desc", club_id=None) -> str:
    """club_id=None -> wszystkie kluby (tylko filtr kadencji)."""
    # p_p_id bez wiodącego podkreślnika (tak jak w linkach BIP). Z podkreślnikiem
    # Liferay nie kieruje parametrów do portletu i zawsze zwraca 1. stronę bez filtrów.
    params = "&".join([
        "p_p_id=" + portlet.lstrip("_"),
        "p_p_lifecycle=0",
        "p_p_state=normal",
        "p_p_mode=view",
        portlet + "_mvcPath=/view.jsp",
        portlet + "_cur=" + str(page),
        portlet + "_sortType=date",
        portlet + "_orderByType=" + order,
        portlet + "_categoryIds=,,,,%d,%s" % (config.KADENCJA_ID, "" if club_id is None else int(club_id)),
    ])
    return config.SEARCH_URL + "?" + params


def _row_fields(item) -> dict:
    fields = {}
    for row in item.select(".search-entry-data-row"):
        label = row.select_one(".search-entry-data-label")
        value = row.find("dd")
        if label and value:
            key = " ".join(label.get_text(" ", strip=True).split())
            fields.setdefault(key, " ".join(value.get_text(" ", strip=True).split()))
    return fields


def parse_list_page(html: str):
    total = None
    match = _TOTAL_RE.search(html)
    if match:
        total = int(next(group for group in match.groups() if group))
    soup = BeautifulSoup(html, "html.parser")
    documents = []
    seen_on_page = set()
    for link in soup.select("li.search-entry-list-item a[href]"):
        path = link["href"].split("?")[0]
        if config.DETAIL_PREFIX not in path:
            continue
        path = path[path.index(config.DETAIL_PREFIX):]
        slug = path[len(config.DETAIL_PREFIX):]
        fields = _row_fields(link)
        types = _TYPE_RE.findall(slug)
        number = re.sub(r"\D", "", fields.get("Numer", ""))
        if not number:
            numbers = _SLUG_NUMBER_RE.findall(slug)
            number = numbers[-1] if numbers else ""
        if not number:
            continue
        typ = types[-1] if types else "interpelacja"
        document = {
            "id": "%s-%s" % (typ, number),
            "typ": typ,
            "numer": int(number),
            "data_listy": fields.get("Data"),
            "slug": slug,
            "url_bip": config.BIP_BASE + path,
        }
        if document["id"] in seen_on_page:
            continue
        seen_on_page.add(document["id"])
        documents.append(document)
    return total, documents


def fetch_all(*, order: str = "desc", max_pages: int = 400, club_ids=None, date_from: str = None) -> list:
    """Dokumenty kadencji 2024-2029 od date_from (ISO), najnowsze najpierw.

    club_ids=None -> jedno przejscie bez filtra klubu (wszystkie kluby i niezrzeszeni).
    club_ids=[...] -> osobne przejscie dla kazdego ID kategorii klubu (wyniki sumowane).
    """
    portlet = discover_portlet()
    if club_ids:
        merged, seen_ids = [], set()
        for club_id in club_ids:
            for document in _fetch_pass(portlet, order, max_pages, club_id, date_from):
                if document["id"] not in seen_ids:
                    seen_ids.add(document["id"])
                    merged.append(document)
        return merged
    documents = _fetch_pass(portlet, order, max_pages, None, date_from)
    if not documents:
        raise RuntimeError("Wyszukiwarka BIP nie zwrocila wynikow - zmiana layoutu albo filtrow?")
    return documents


def _fetch_pass(portlet: str, order: str, max_pages: int, club_id, date_from) -> list:
    collected = []
    seen = set()
    page = 1
    while page <= max_pages:
        total, documents = parse_list_page(http.get_text(list_page_url(portlet, page, order=order, club_id=club_id)))
        if page == 1:
            print("BIP: wyszukiwarka (%s) podaje %s wynikow w kadencji" % (
                "wszystkie kluby" if club_id is None else "klub %s" % club_id, "?" if total is None else total))
        fresh = [document for document in documents if document["id"] not in seen]
        if not fresh:
            break
        in_scope = [d for d in fresh if not date_from or not d.get("data_listy") or d["data_listy"] >= date_from]
        for document in fresh:
            seen.add(document["id"])
        collected.extend(in_scope)
        # lista jest posortowana od najnowszych: cała strona starsza niż zakres = koniec
        if date_from and order == "desc" and not in_scope:
            break
        if total is not None and len(seen) >= total:
            break
        page = page + 1
    return collected


def probe_club_categories() -> list:
    """Szuka w formularzu wyszukiwarki kategorii wygladajacych na kluby: [(id, etykieta)]."""
    html = http.get_text(config.SEARCH_URL)
    candidates = []
    for match in re.finditer(r'value="(\d{4,9})"[^>]*>\s*([^<]{3,160})<', html):
        label = " ".join(match.group(2).split())
        candidates.append((int(match.group(1)), label))
    keywords = ("klub", "koalic", "prawo", "lewica", "niezrzesz", "platforma")
    unique = []
    for category_id, label in candidates:
        if any(k in label.lower() for k in keywords) and (category_id, label) not in unique:
            unique.append((category_id, label))
    return unique
