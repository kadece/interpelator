"""Przypisanie dokumentow do klubow i radnych (pole "Klub" z BIP + zapasowy config/radni.yml)."""
import re
import unicodedata

import yaml

from . import config


def normalize(text: str) -> str:
    decomposed = unicodedata.normalize("NFKD", (text or "").lower().replace("ł", "l"))
    plain = "".join(ch for ch in decomposed if not unicodedata.combining(ch))
    return " ".join(re.sub(r"[^a-z0-9]+", " ", plain).split())


def load_clubs() -> dict:
    with open(config.KLUBY_PATH, encoding="utf-8") as handle:
        return yaml.safe_load(handle) or {}


def load_radni() -> list:
    if not config.RADNI_PATH.exists():
        return []
    with open(config.RADNI_PATH, encoding="utf-8") as handle:
        return (yaml.safe_load(handle) or {}).get("radni", [])


def _pattern(raw: str):
    word = re.escape(normalize(raw))
    if len(word) <= 4:
        return re.compile(r"\b" + word + r"\b")
    return re.compile(r"\b" + word)


def clubs_in_text(text: str, clubs_cfg: dict) -> list:
    """Kody klubow wymienionych w tekscie, w kolejnosci wystapienia."""
    normalized = normalize(text)
    if not normalized:
        return []
    found = []
    for code, club in (clubs_cfg.get("kluby") or {}).items():
        positions = [m.start() for p in club.get("wzorce", []) for m in _pattern(p).finditer(normalized)]
        if positions and any(_pattern(p).search(normalized) for p in club.get("wyklucz", [])):
            continue
        if positions:
            found.append((min(positions), code))
    return [code for _, code in sorted(found)]


GROUP_AUTHOR = "Grupa radnych"


def members(club: str, radni_cfg: list) -> list:
    """Radni klubu z config/radni.yml w zapisie BIP ("Nazwisko Imię")."""
    result = []
    for radny in radni_cfg:
        if any(period.get("klub") == club for period in radny.get("kluby", [])):
            parts = radny.get("nazwa", "").split()
            result.append(" ".join(parts[1:] + parts[:1]) if len(parts) > 1 else radny.get("nazwa", ""))
    return result


def is_member(name: str, club_members: list) -> bool:
    return _name_key(name) in {_name_key(member) for member in club_members}


def split_names(raw: str) -> list:
    if not raw:
        return []
    parts = re.split(r"\s*(?:[,;\n]|\boraz\b)\s*", raw)
    # BIP dopisuje klub w nawiasie do nazwiska ("Mazurek Piotr (pis)") - nie jest częścią nazwiska
    parts = [re.sub(r"\s*\([^)]*\)\s*$", "", part) for part in parts]
    return [" ".join(part.split()) for part in parts if part and part.strip()]


def canonical_name(name: str, radni_cfg: list) -> str:
    """Wariant nazwiska z BIP (literówka) -> nazwa kanoniczna z config/radni.yml."""
    key = _name_key(name)
    for radny in radni_cfg:
        names = [radny.get("nazwa", "")] + list(radny.get("aliasy") or [])
        if any(_name_key(alias) == key for alias in names if alias):
            return radny.get("nazwa") or name
    return name


def _name_key(name: str) -> frozenset:
    return frozenset(normalize(name).split())


def club_of_radny(name: str, date: str, radni_cfg: list):
    key = _name_key(name)
    for radny in radni_cfg:
        if _name_key(radny.get("nazwa", "")) != key:
            continue
        for period in radny.get("kluby", []):
            start = str(period.get("od") or "0000-00-00")
            end = str(period.get("do") or "9999-99-99")
            if not date or start <= date <= end:
                return period.get("klub")
    return None


def iso_date(raw: str):
    """'13.06.2024' / '2024-06-13' -> '2024-06-13' (albo None)."""
    if not raw:
        return None
    match = re.search(r"(\d{4})-(\d{2})-(\d{2})", raw)
    if match:
        return match.group(0)
    match = re.search(r"(\d{1,2})\.(\d{1,2})\.(\d{4})", raw)
    if match:
        return "%s-%02d-%02d" % (match.group(3), int(match.group(2)), int(match.group(1)))
    return None


def assign(document: dict, clubs_cfg: dict, radni_cfg: list) -> None:
    """Ustawia document['radni'] (lista nazwisk) i document['kluby'] (lista kodow)."""
    if not document.get("radny") and (document.get("slug") or "").startswith("grupa-radnych"):
        # BIP nie podaje nazwisk przy pismach grupy radnych (są tylko w PDF-ie)
        document["radny"] = GROUP_AUTHOR
    names = [canonical_name(name, radni_cfg) for name in split_names(document.get("radny") or "")]
    codes = clubs_in_text(document.get("klub") or "", clubs_cfg)
    if len(codes) < max(1, len(names)):
        date = iso_date(document.get("data"))
        for name in names:
            code = club_of_radny(name, date, radni_cfg)
            if code and code not in codes:
                codes.append(code)
    document["radni"] = names
    document["kluby"] = codes or ["inne"]


def club_meta(clubs_cfg: dict) -> dict:
    meta = {code: {"nazwa": c.get("nazwa", code), "kolor": c.get("kolor", "#888"),
                   "skrot": c.get("skrot", code)}
            for code, c in (clubs_cfg.get("kluby") or {}).items()}
    other = clubs_cfg.get("inne") or {}
    meta["inne"] = {"nazwa": other.get("nazwa", "inne"), "kolor": other.get("kolor", "#8A8F98"),
                    "skrot": other.get("skrot", "Niezrzeszeni")}
    return meta
