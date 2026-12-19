"""Słownik i parser radnych rad DZIELNICOWYCH (osobny od pipeline/kluby.py — miasto).

Pole "radny" w BIP dzielnic to LISTA OSOB oddzielonych spacją (bez przecinkow),
w dodatku z wariantami zapisu: inna kolejnosc ("Jarosław Oborski" /
"Oborski Jarosław"), myślniki ("Przychodzień-Schmidt" / "Przychodzień Schmidt"),
podwojne imiona ("Ślaski Piotr Cezary" / "Ślaski Piotr"), literowki.

Słownik zycie w config/radni-dzielnice.yml: nazwa kanoniczna (Nazwisko Imię),
klub (kanoniczna nazwa z config/kluby-dzielnice.yml — zrodlo skrotu) i aliasy
(warianty zapisu o innym zbiorze tokenow). Parser dopasowuje osoby w surowym
stringu greedy: najpierw najrzadszy token (występujacy w najmniejszej liczbie
osob), potem najdluzszy pasujacy alias — dzieki temu "Antosiuk Maciej Antosiuk
Piotr ..." parsuję poprawnie jako dwie rozne osoby.

Surowe dane w data/dzielnice/*.json zostaja nietkniete; parsowanie następuje
przy budowie strony (_payload w pipeline/dzielnice.py).

Uzycie:
  python -m pipeline.radni_dzielnice raport
"""
import argparse
import re
import unicodedata
from collections import Counter

from . import config

RADNI_PATH = config.REPO_ROOT / "config" / "radni-dzielnice.yml"
KLUBY_PATH = config.REPO_ROOT / "config" / "kluby-dzielnice.yml"

_CACHE = None
_Skroty_CACHE = None


def _norm_token(token):
    s = unicodedata.normalize("NFKD", token.lower().replace("ł", "l"))
    s = "".join(ch for ch in s if not unicodedata.combining(ch))
    return re.sub(r"[^a-z0-9]+", "", s)


def toks(raw):
    """Surowy string -> lista (znormalizowany token, oryginalny podtoken).

    Myślniki i inne znaki niealfanumeryczne są separatorami, wiec
    'Przychodzień-Schmidt' i 'Przychodzień Schmidt' dają te same tokeny."""
    out = []
    for orig in re.findall(r"[^\s,;]+", raw or ""):
        for sub in re.findall(r"[^\W_]+", orig):
            norm = _norm_token(sub)
            if norm:
                out.append((norm, sub))
    return out


def _alias_sets(nazwa, aliasy):
    sets = {frozenset(t for t, _ in toks(nazwa))}
    for a in aliasy or []:
        sets.add(frozenset(t for t, _ in toks(a)))
    # Kolejnosc deterministyczna: iteracja po secie zalezalaby od PYTHONHASHSEED,
    # co rozjezdzalo kolejnosc 'radni' w dane.json miedzy buildami.
    return sorted((s for s in sets if s), key=lambda s: (len(s), tuple(sorted(s))))


def load_radni() -> dict:
    """config/radni-dzielnice.yml -> {slug: [{nazwa, klub, aliasy:[frozenset]}]}."""
    global _CACHE
    if _CACHE is None:
        import yaml
        with open(RADNI_PATH, encoding="utf-8") as handle:
            raw = yaml.safe_load(handle) or {}
        _CACHE = {}
        for slug, osoby in (raw.get("radni") or raw).items():
            if not isinstance(osoby, list):
                continue
            _CACHE[slug] = [
                {
                    "nazwa": o["nazwa"],
                    "klub": o.get("klub") or "",
                    "aliasy": _alias_sets(o["nazwa"], o.get("aliasy")),
                }
                for o in osoby
            ]
    return _CACHE


def skroty_klubow() -> dict:
    """config/kluby-dzielnice.yml (sekcja skroty) -> {kanoniczny klub: skrot}."""
    global _Skroty_CACHE
    if _Skroty_CACHE is None:
        import yaml
        with open(KLUBY_PATH, encoding="utf-8") as handle:
            raw = yaml.safe_load(handle) or {}
        _Skroty_CACHE = raw.get("skroty") or {}
    return _Skroty_CACHE


def parse_tokens(tokens, osoby):
    """Rdzeń parsowania: tokens = [(norm, orig)], osoby = [{nazwa, aliasy:[frozenset]}].

    Greedy: najpierw najrzadszy token (w najmnieszej liczbie osob), potem
    najdluzszy pasujacy alias. Zwraca (lista kanonicznych nazw, leftover orig)."""
    remaining = list(tokens)
    out = []
    while remaining:
        rset = {t for t, _ in remaining}

        def candidates(token):
            return [p for p in osoby if any(token in a for a in p["aliasy"])]

        matched = False
        for token in sorted(rset, key=lambda t: (len(candidates(t)), t)):
            cands = []
            for p in candidates(token):
                contained = [a for a in p["aliasy"] if a <= rset]
                if contained:
                    cands.append((max(len(a) for a in contained), p["nazwa"], p, contained))
            if not cands:
                continue
            cands.sort(key=lambda c: (-c[0], c[1]))
            _, _, person, contained = cands[0]
            alias = max(contained, key=len)
            out.append(person["nazwa"])
            for tok in alias:
                for i, (t, _) in enumerate(remaining):
                    if t == tok:
                        del remaining[i]
                        break
            matched = True
            break
        if not matched:
            break
    return out, [orig for _, orig in remaining]


def parse_radny(raw, slug):
    """Surowy string pola 'radny' -> (lista kanonicznych nazw, leftover tokeny).

    Leftover to oryginalne tokeny, ktorych nie dopasowano do zadnej osoby
    (wyłapuje je raport; na stronie pokazywane są jako fragment)."""
    osoby = load_radni().get(slug) or []
    return parse_tokens(toks(raw), osoby)


def skrot_dla(nazwa, slug):
    """Skrot klubu osoby (z sekcji skroty config/kluby-dzielnice.yml)."""
    for p in load_radni().get(slug) or []:
        if p["nazwa"] == nazwa:
            return skroty_klubow().get(p["klub"], "")
    return ""


def cmd_raport(args):
    from . import dzielnice

    print("=== Radni dzielnic: raport parsowania ===")
    for d in dzielnice.load_dzielnice():
        slug = d["slug"]
        nieparsowane = Counter()
        osoby_counter = Counter()
        for doc in dzielnice.load_documents(slug):
            raw = (doc.get("radny") or "").strip()
            if not raw:
                continue
            names, leftover = parse_radny(raw, slug)
            for n in names:
                osoby_counter[n] += 1
            if leftover:
                nieparsowane[" ".join(leftover)] += 1
        print("\n%s: %d osob w slowniku, %d roznych osob w danych" % (
            slug, len(load_radni().get(slug) or []), len(osoby_counter)))
        if nieparsowane:
            print("  NIEPARSOWANE fragmenty:")
            for frag, n in nieparsowane.most_common():
                print("    %4d  %s" % (n, frag))
        znane = {p["nazwa"] for p in load_radni().get(slug) or []}
        nieznane = set(osoby_counter) - znane
        if nieznane:
            print("  OSOBY SPOZA SLOWNIKA: %s" % sorted(nieznane))


def main(argv=None):
    parser = argparse.ArgumentParser(description="Radni rad dzielnic: parser i raport")
    sub = parser.add_subparsers(dest="command", required=True)
    p_raport = sub.add_parser("raport", help="nieparsowane fragmenty i osoby spoza slownika")
    p_raport.set_defaults(func=cmd_raport)
    args = parser.parse_args(argv)
    args.func(args)


if __name__ == "__main__":
    main()
