"""Parser strony szczegółów dokumentu w BIP (metadane + linki do PDF)."""
import re
import unicodedata
from urllib.parse import unquote, urljoin

from bs4 import BeautifulSoup


def _text(element) -> str:
    if element is None:
        return ""
    return " ".join(element.get_text(" ", strip=True).split())


def parse_detail(html: str, url: str, *, district=False) -> dict:
    soup = BeautifulSoup(html, "html.parser")
    article = soup.select_one("article.bip-article") or soup

    fields = {}
    for tile in article.select(".bip-article-data-tile"):
        label = _text(tile.find(["dt", "h3"]))
        value = _text(tile.find(["dd", "p"]))
        if label and value and label not in fields:
            fields[label] = value

    files = []
    for link in article.select("a[href]"):
        href = link.get("href", "")
        lowered = href.lower().split("?")[0]
        if ".pdf" not in lowered and ".docx" not in lowered:
            continue
        tile = link.find_parent(class_="sublist-container") or link.find_parent(class_="sublist-item") or link.find_parent(class_="bip-article-data-tile")
        label = _text(tile.find(["dt", "h3"])) if tile else ""
        if district:
            action = _normalize(link.get("aria-label", ""))
            if action.startswith("pobierz odpowiedz"):
                label = "Odpowiedź"
            elif action.startswith(("pobierz interpelac", "pobierz zapytanie")):
                label = "Interpelacja/zapytanie"
        filename = _text(link)
        if not filename.lower().endswith((".pdf", ".docx")):
            # nazwa pliku z adresu: /documents/53790/1628178/2292_int_..._Borowska.pdf/<uuid>?t=...
            segments = [unquote(s) for s in href.split("?")[0].split("/")]
            filename = next((s for s in reversed(segments) if s.lower().endswith((".pdf", ".docx"))), filename)
            if not filename.lower().endswith((".pdf", ".docx")) and tile:
                for span in tile.select("span, p"):
                    candidate = _text(span)
                    if candidate.lower().endswith((".pdf", ".docx")):
                        filename = candidate
                        break
        item = (label, urljoin(url, href), filename)
        if item not in files:
            files.append(item)

    pdfs = [f for f in files if ".pdf" in f[1].lower().split("?")[0]]
    docxs = [f for f in files if ".docx" in f[1].lower().split("?")[0]]
    answers = [f for f in pdfs if "odpowiedz" in _normalize(f[0])]
    if not answers and not any(f[0] for f in pdfs):
        # bez etykiet plików: odpowiedź bywa oznaczona literą "a" w nazwie ("123a.pdf");
        # nie gdy są etykiety - pliki Rady Warszawy kończą się nazwiskiem ("..._Borowska.pdf")
        answers = [f for f in pdfs if re.search(r"\d+a\.pdf$", f[2].lower())]
    # "Odpowiedź" bywa tylko pismem o przedłużeniu terminu ("2214_przed_16_11_2026_Zablocki.pdf")
    extensions = [f for f in answers if _is_extension(f[2])]
    real_answers = [f for f in answers if f not in extensions]
    odpowiedz = real_answers[0] if real_answers else None
    pisma = [f for f in pdfs if f not in answers and "odpowiedz" not in _normalize(f[0])]
    if district:
        # Na Woli zdjęcia w PDF bywają przed tekstem interpelacji.
        # Jeśli BIP opisał wszystkie pliki jako załączniki, zachowujemy link,
        # ale nie wysyłamy go automatycznie do płatnego OCR.
        pisma.sort(key=lambda f: is_supplement(f[2]))
    pismo = pisma[0] if pisma else None

    status_raw = fields.get("Odpowiedź", "")
    if "udzielono" in status_raw.lower() and status_raw.strip().lower() != "nie udzielono":
        status = "udzielono" if odpowiedz or not extensions else "przedluzono"
    else:
        status = "nie udzielono" if status_raw else ""
    numer = re.sub(r"\D", "", fields.get("Numer", ""))
    result = {
        "typ": (fields.get("Interpelacja/zapytanie") or "").strip().lower() or None,
        "numer": int(numer) if numer else None,
        "data": fields.get("Data"),
        "temat": fields.get("W sprawie"),
        "radny": fields.get("Radny"),
        "klub": fields.get("Klub"),
        "kadencja": fields.get("Kadencja"),
        "status": status,
        "pdf_pismo_url": pismo[1] if pismo else None,
        "pdf_pismo_nazwa": pismo[2] if pismo else None,
        "pdf_odpowiedz_url": odpowiedz[1] if odpowiedz else None,
        "pdf_odpowiedz_nazwa": odpowiedz[2] if odpowiedz else None,
        "docx_pismo_url": _text_version(pismo, docxs),
        "docx_odpowiedz_url": _text_version(odpowiedz, docxs),
        "pdf_przedluzenie_url": extensions[0][1] if extensions else None,
    }
    if district:
        # BIP publikuje również dokumenty wyłącznie w DOCX, czasem w kilku częściach.
        for kind, pdf in (("pismo", pismo), ("odpowiedz", odpowiedz)):
            group = []
            for label, href, name in docxs:
                role = _normalize(label)
                if kind == "odpowiedz":
                    if "odpowiedz" not in role or _is_extension(name):
                        continue
                elif "interpelac" not in role and "zapytan" not in role:
                    continue
                if href not in group:
                    group.append(href)
            if not group:
                continue
            if not pdf:
                result["docx_" + kind + "_url"] = group[0]
                if len(group) > 1:
                    result["docx_" + kind + "_urls"] = group
            elif len(group) == 1 and not result["docx_" + kind + "_url"]:
                # np. 1659-interpelacja-skan.pdf i 1659-interpelacja.docx
                stem = re.sub(r"[-_ +]skan$", "", _stem(pdf[2]))
                if any(href == group[0] and _stem(name) == stem for _, href, name in docxs):
                    result["docx_" + kind + "_url"] = group[0]
    return result


def is_supplement(filename: str) -> bool:
    name = _normalize(unquote(filename or ""))
    return bool(re.search(r"(?:^|[^a-z0-9])(?:zalacznik(?:i)?|zdjecie|zdjecia|fotografia)(?:[^a-z]|$)", name))


def _is_extension(filename: str) -> bool:
    name = _normalize(filename)
    return bool(re.search(r"(^|[_\- ])przed([_\- ]|$)|przedluz", name))


def _stem(filename: str) -> str:
    name = _normalize(filename).rsplit(".", 1)[0]
    return re.sub(r"[_\- ]*wersja[_\- ]*tekstowa$", "", name)


def _text_version(pdf, docxs: list):
    """Wersja tekstowa (.docx) danego PDF-u: ta sama nazwa + "_wersja_tekstowa"."""
    if not pdf:
        return None
    wanted = _stem(pdf[2])
    for docx in docxs:
        if _stem(docx[2]) == wanted:
            return docx[1]
    return None

def _normalize(text: str) -> str:
    """Male litery bez polskich znakow ("Odpowiedź" -> "odpowiedz")."""
    decomposed = unicodedata.normalize("NFKD", (text or "").lower().replace("ł", "l"))
    return "".join(ch for ch in decomposed if not unicodedata.combining(ch))
