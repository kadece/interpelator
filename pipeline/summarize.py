"""Krotkie, neutralne podsumowania tresci pisma i odpowiedzi (model jezykowy, opcjonalne)."""
import re

from . import llm

PROMPT = (
    "Streszczasz interpelacje i zapytania radnych Rady m.st. Warszawy do publicznej mapy, "
    "na ktorej sa pisma radnych WSZYSTKICH klubow. Pisz rzeczowo i neutralnie, bez ocen, "
    "bez przymiotnikow wartosciujacych, w trzeciej osobie (\"Radny pyta...\", "
    "\"Radna wnioskuje...\", \"Radni wnioskuja...\", \"Urzad odpowiada...\", \"Prezydent odpowiada...\"). "
    "Forme Radny / Radna / Radni dobierz wedlug podpisu autora w pismie (np. \"Radna m.st. "
    "Warszawy\") i liczby autorow podanych nizej. Kazde pole: 1-2 krotkie zdania, razem najwyzej 45 slow - "
    "tylko sedno sprawy, bez wyliczania wszystkich pytan, podstaw prawnych i nazw komorek urzedu. "
    "Zacznij od razu od tresci: bez sygnatury sprawy, daty, numeru ani tytulu pisma. "
    "Nie podawaj imion i nazwisk osob prywatnych ani ich adresow.\n"
    "1) pole \"pismo\" - czego dotyczy pismo i o co radny pyta / wnioskuje,\n"
    "2) pole \"odpowiedz\" - co odpowiada Prezydent m.st. Warszawy lub urzad (konkret: zgoda, odmowa, termin, "
    "przekazanie do innej jednostki); jesli tresc odpowiedzi jest pusta, zostaw puste pole.\n"
    "Jeśli urząd tylko przekazuje sprawę, podaj komu i w jakim celu. Nie dopisuj decyzji. "
    "Jeśli załącznik jedynie powtarza pytania, zaznacz to w polu odpowiedz.\n"
    'Zwroc TYLKO JSON: {"pismo": "...", "odpowiedz": "..."}\n\n'
)

# sygnatury (UD-XI-WOR.0003.115.2026), daty i słowa "zapytanie/interpelacja" na początku streszczenia
_LEADING_JUNK = re.compile(
    r"^(?:\s*(?:[A-Z]{2,}[-\w]*\.[\d.]+\d|\d{1,2}[./]\d{1,2}[./]\d{4}\s*r?\.?|"
    r"(?:interpelacja|zapytanie|wniosek)\b(?:\s+nr\s*\d+)?)[\s,:;-]*)+",
    flags=re.IGNORECASE)


def clean_summary(text: str) -> str:
    """Usuwa z początku sygnaturę/datę; zaczyna od 'Radny...' jeśli model wkleił tytuł przed nim."""
    text = _LEADING_JUNK.sub("", text or "").strip()
    match = re.search(r"\b(Radn[ayi]|Zarząd|Zarzad|Urząd|Burmistrz|Zastępca|Prezydent|Wiceprezydent|Biuro|Dyrektor)\b", text)
    prefix = re.sub(r"\b(?:ul|al|pl|nr|im|św|gen|ks|os|r)\.", "", text[:match.start()] if match else "",
                    flags=re.IGNORECASE)
    if match and 0 < match.start() <= 200 and not re.search(r"[.!?]\s", prefix):
        text = text[match.start():]  # przed "Radny pyta..." był tylko przepisany tytuł pisma
    return text[:1].upper() + text[1:] if text else text


def _as_text(value) -> str:
    """Model czasem zwraca w polu obiekt albo listę zamiast zdania - sklejamy tekst."""
    if value is None:
        return ""
    if isinstance(value, str):
        return value.strip()
    if isinstance(value, dict):
        return " ".join(_as_text(v) for v in value.values()).strip()
    if isinstance(value, (list, tuple)):
        return " ".join(_as_text(v) for v in value).strip()
    return str(value).strip()


def summarize(document: dict) -> None:
    """Uzupelnia document o podsumowanie_pismo / podsumowanie_odpowiedz (auto)."""
    if not llm.available():
        return
    try:
        parsed = llm.chat_json(summary_prompt(document), timeout=120)
    except Exception as error:  # noqa: BLE001 - podsumowanie nie moze zepsuc update'u
        print("  ! podsumowanie %s nie powiodlo sie: %s" % (document.get("id"), error))
        if document.get("podsumowanie_odpowiedz") is None:
            document["podsumowanie_odpowiedz"] = ""
        return
    apply_summary(document, parsed)


def summary_prompt(document: dict) -> str:
    missing = []
    if not document.get("podsumowanie_pismo"):
        missing.append("pismo")
    if document.get("tresc_odpowiedzi") and not document.get("podsumowanie_odpowiedz"):
        missing.append("odpowiedz")
    return (
        PROMPT
        + "Uzupełnij wyłącznie pola: " + ", ".join(missing) + ". Pozostałe pozostaw puste.\n"
        + "AUTORZY (BIP): " + (", ".join(document.get("radni") or []) or "nieznani") + "\n"
        + "TEMAT: " + (document.get("temat") or "") + "\n\n"
        + "PISMO (OCR):\n" + ((document.get("tresc") or "")[:8000] if "pismo" in missing else "") + "\n\n"
        + "ODPOWIEDZ (OCR):\n" + (document["tresc_odpowiedzi"][:8000] if "odpowiedz" in missing else "")
    )


def apply_summary(document: dict, parsed: dict) -> None:
    parsed = parsed or {}
    if not document.get("podsumowanie_pismo"):
        document["podsumowanie_pismo"] = clean_summary(_as_text(parsed.get("pismo"))) or None
    if not document.get("podsumowanie_odpowiedz"):
        answer = parsed.get("odpowiedz") or parsed.get("odpowiedź")
        document["podsumowanie_odpowiedz"] = clean_summary(_as_text(answer))
    document["podsumowanie_auto"] = True
