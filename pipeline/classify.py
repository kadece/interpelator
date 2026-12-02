"""Klasyfikacja tematyczna (kategorie) i obszary nazwane wprost w treści.

Kategorie: najpierw model językowy na pełnej treści pisma z OCR (wybiera tylko z listy
w config/taxonomy.yml), bez modelu - słownik słów kluczowych.
Obszar MSI ustala geo.locate z położenia punktów (ulica -> obszar); tutaj zapisujemy tylko
obszary nazwane wprost w piśmie (obszary_tekst) - zapas dla pism bez punktów na mapie.
"""
import json
import unicodedata

import yaml

from . import config, llm


def normalize(text: str) -> str:
    decomposed = unicodedata.normalize("NFKD", (text or "").lower())
    return "".join(ch for ch in decomposed if not unicodedata.combining(ch))


def load_taxonomy() -> dict:
    with open(config.TAXONOMY_PATH, encoding="utf-8") as handle:
        return yaml.safe_load(handle) or {}


def load_overrides() -> dict:
    if not config.OVERRIDES_PATH.exists():
        return {}
    with open(config.OVERRIDES_PATH, encoding="utf-8") as handle:
        return yaml.safe_load(handle) or {}


def _match_labels(text: str, mapping: dict) -> list:
    normalized = normalize(text)
    found = []
    for label, keywords in (mapping or {}).items():
        if label == "inne" or not keywords:
            continue
        if any(normalize(kw) in normalized for kw in keywords):
            found.append(label)
    return found


def _llm_labels(text: str, allowed: list, kind: str) -> list:
    prompt = (
        "Ponizej dokument radnego Rady m.st. Warszawy. Wybierz najbardziej "
        "pasujace etykiety typu '" + kind + "' WYLICZNIE z listy: " + json.dumps(allowed, ensure_ascii=False) + ". "
        'Odpowiedz TYLKO JSON-em: {"etykiety": ["..."], "pewnosc": 0.0} (pewnosc 0-1). '
        "Jesli zadna nie pasuje, zwroc pusta liste.\n\n" + (text or "")[:6000]
    )
    try:
        parsed = llm.chat_json(prompt, timeout=120)
        confidence = float(parsed.get("pewnosc", 0))
        if confidence < 0.5:
            return []
        return [label for label in parsed.get("etykiety", []) if label in allowed]
    except Exception:  # noqa: BLE001 - bledy klasyfikacji nie blokuja pipeline'u
        return []


def topics_prompt(document: dict, allowed: list) -> str:
    text = "TYTUL: " + (document.get("temat") or "") + "\n\nTRESC PISMA (OCR):\n" + (document.get("tresc") or "")
    return (
        "Ponizej pismo radnego Rady m.st. Warszawy. Przypisz mu od 1 do 3 kategorii tematycznych "
        "WYLACZNIE z listy: " + json.dumps(allowed, ensure_ascii=False) + ". Kieruj sie tym, czego sprawa "
        "naprawde dotyczy (nie pojedynczymi slowami). Pierwsza kategoria = glowna. "
        'Odpowiedz TYLKO JSON-em: {"kategorie": ["..."]}\n\n' + text[:8000]
    )


def allowed_topics(taxonomy: dict) -> list:
    return [t for t in (taxonomy.get("tematy") or {}).keys() if t != "inne"]


def apply_topics(document: dict, parsed: dict, taxonomy: dict) -> None:
    """Kategorie z odpowiedzi modelu (tryb wsadowy); pusta odpowiedź -> słownik."""
    text = " ".join(part for part in (document.get("temat"), document.get("tresc")) if part)
    document["obszary_tekst"] = sorted(set(_match_labels(text, taxonomy.get("ulice", {}))))
    topics = topics_from_reply(parsed, allowed_topics(taxonomy))
    document["tematy_llm_proba"] = True
    source = "llm" if topics else "slownik"
    if not topics:
        topics = sorted(set(_match_labels(text, taxonomy.get("tematy", {}))))[:3]
    document["tematy"] = topics if topics else (["inne"] if document.get("temat") else [])
    document["tematy_zrodlo"] = source


def topics_from_reply(parsed: dict, allowed: list) -> list:
    labels = (parsed or {}).get("kategorie") or (parsed or {}).get("etykiety") or []
    result = []
    for label in labels if isinstance(labels, list) else []:
        if label in allowed and label not in result:
            result.append(label)
    return result[:3]


def _llm_topics(document: dict, allowed: list) -> list:
    try:
        parsed = llm.chat_json(topics_prompt(document, allowed), timeout=120)
    except Exception as error:  # noqa: BLE001 - bledy klasyfikacji nie blokuja pipeline'u
        # None = model nie odpowiedział (np. limit zapytań) -> ponowimy w następnym przebiegu
        print("  ! kategorie LLM %s: %s" % (document.get("id"), str(error)[:120]))
        return None
    return topics_from_reply(parsed, allowed)


def classify(document: dict, taxonomy: dict, *, use_llm: bool = True) -> None:
    text = " ".join(part for part in (document.get("temat"), document.get("tresc")) if part)
    document["obszary_tekst"] = sorted(set(_match_labels(text, taxonomy.get("ulice", {}))))
    allowed = [t for t in (taxonomy.get("tematy") or {}).keys() if t != "inne"]
    topics, source = [], "slownik"
    if use_llm and llm.available() and (document.get("tresc") or document.get("temat")):
        topics = _llm_topics(document, allowed)
        if topics is not None:
            document["tematy_llm_proba"] = True
        topics = topics or []
        source = "llm" if topics else "slownik"
    if not topics:
        topics = sorted(set(_match_labels(text, taxonomy.get("tematy", {}))))[:3]
    document["tematy"] = topics if topics else (["inne"] if document.get("temat") else [])
    document["tematy_zrodlo"] = source
    if "obszary" not in document:
        document["obszary"] = list(document["obszary_tekst"])


def apply_overrides(documents: list, overrides: dict) -> None:
    for document in documents:
        rule = (overrides or {}).get(document["id"])
        if not isinstance(rule, dict):
            continue
        if rule.get("obszary") is not None:
            document["obszary"] = rule["obszary"]
        if rule.get("tematy") is not None:
            document["tematy"] = rule["tematy"]
        if "lokalizacje" in rule:
            # lista punktow [{nazwa, lat, lon}] albo [] = swiadomie bez mapy
            points = rule.get("lokalizacje") or []
            document["lokalizacje"] = [dict(point, zrodlo="reczna", precyzja=point.get("precyzja", "reczna"))
                                       for point in points if isinstance(point, dict)]
            document["lokalizacja_status"] = "ok" if document["lokalizacje"] else "brak"
            document["lokalizacja_problemy"] = []
        for field in ("podsumowanie_pismo", "podsumowanie_odpowiedz"):
            if rule.get(field):
                document[field] = rule[field]
                document["podsumowanie_auto"] = False
