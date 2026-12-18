"""Ujednolicenie nazw klubow rad DZIELNICOWYCH (kadencja 2024-2029).

To NIE jest modul klubow Rady m.st. Warszawy (ten zyje w pipeline/kluby.py) —
dzielnice maja wlasne, niechlujne zapisy nazw klubow w BIP: warianty zapisu,
literowki, zmiany nazw w trakcie kadencji. Mapowanie wariant -> nazwa
kanoniczna zyje w config/kluby-dzielnice.yml. Surowe dane w
data/dzielnice/*.json zostaja nietkniete — kanonikalizacja następuje przy
budowie strony (wywolanie z _payload w pipeline/dzielnice.py), wiec proces
OCR i zapis danych zawsze operuja na surowych wartosciach.

Wpisy wieloklubowe ("Klub A, Klub B") sa dzielone po ", " i kazda czesc
mapowana osobno; wynik sklejany z powrotem. Wartosc z przecinkiem wewnatrz
nazwy musi miec wpis w calosci w mapowaniu (dokladne dopasowanie ma
pierwszenstwo przed podzialem).

Uzycie:
  python -m pipeline.kluby_dzielnice raport
"""
import argparse
from collections import Counter

from . import config

MAPPING_PATH = config.REPO_ROOT / "config" / "kluby-dzielnice.yml"

_CACHE = None


def load_mapping() -> dict:
    """config/kluby-dzielnice.yml -> {mapowania: {...}, pozostawione: {...}}."""
    global _CACHE
    if _CACHE is None:
        import yaml
        with open(MAPPING_PATH, encoding="utf-8") as handle:
            raw = yaml.safe_load(handle) or {}
        _CACHE = {
            "mapowania": raw.get("mapowania") or {},
            "pozostawione": raw.get("pozostawione") or {},
        }
    return _CACHE


def canonical(raw) -> str:
    """Surowa wartosc pola 'klub' z BIP -> nazwa kanoniczna.

    Puste pole -> "Niezrzeszeni" (decyzja opiekuna projektu). Wartosc bez
    wpisu w mapowaniu przechodzi bez zmian (i wypada w raporcie jako
    kandydat do zmapowania).
    """
    value = (raw or "").strip()
    if not value:
        return "Niezrzeszeni"
    mapowania = load_mapping()["mapowania"]
    if value in mapowania:
        return mapowania[value]
    if ", " in value:
        return ", ".join(canonical(part) for part in value.split(", "))
    return value


def _covered(raw: str) -> bool:
    """Czy surowa wartosc jest obslugiwana (mapowanie / swiadome pozostawienie
    / wpis wieloklubowy zlozony z obslugiwanych czesci)?"""
    value = (raw or "").strip()
    if not value:
        return True
    mapping = load_mapping()
    if value in mapping["mapowania"] or value in mapping["pozostawione"]:
        return True
    if ", " in value:
        return all(_covered(part) for part in value.split(", "))
    return False


def cmd_raport(args) -> None:
    from . import dzielnice

    mapping = load_mapping()
    wszystkie_raw = Counter()
    print("=== Ujednolicenie klubow dzielnic: raport ===")
    for d in dzielnice.load_dzielnice():
        docs = dzielnice.load_documents(d["slug"])
        before = Counter(x.get("klub") or "" for x in docs)
        after = Counter(canonical(x.get("klub")) for x in docs)
        wszystkie_raw.update(before)
        zmiany = [(raw, n) for raw, n in before.items() if canonical(raw) != raw]
        if not zmiany:
            continue
        print("\n%s: %d -> %d nazw klubow" % (d["slug"], len(before), len(after)))
        for raw, n in sorted(zmiany, key=lambda x: -x[1]):
            print("  %5d  %s  ->  %s" % (n, raw or "(puste)", canonical(raw)))

    print("\n=== Globalnie: %d surowych nazw ===" % len(wszystkie_raw))
    kanoniczne = {canonical(raw) for raw in wszystkie_raw}
    print("=== Po ujednoliceniu: %d nazw kanonicznych ===" % len(kanoniczne))
    print("\n--- Wartosci spoza mapowan (przechodza bez zmian) ---")
    for raw, n in wszystkie_raw.most_common():
        if not raw or raw in mapping["mapowania"]:
            continue  # zmapowane (takze mapowania identycznosciowe)
        if _covered(raw):
            status = "swiadomie" if raw in mapping["pozostawione"] else "wpis wieloklubowy"
        else:
            status = "DO ZMAPOWANIA"
        print("  %5d  [%s] %s" % (n, status, raw))
    print("\n--- Decyzje do weryfikacji (sekcja 'pozostawione') ---")
    for raw, komentarz in mapping["pozostawione"].items():
        print("  %r: %s" % (raw or "(puste)", komentarz))


def main(argv=None) -> None:
    parser = argparse.ArgumentParser(description="Ujednolicenie nazw klubow dzielnic")
    sub = parser.add_subparsers(dest="command", required=True)
    p_raport = sub.add_parser("raport", help="raport scalien i wartosci do zmapowania")
    p_raport.set_defaults(func=cmd_raport)
    args = parser.parse_args(argv)
    args.func(args)


if __name__ == "__main__":
    main()
