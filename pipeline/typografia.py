"""Polska typografia w gotowym HTML: twarde spacje po sierotach i przed wdowami.

- sierota: jednoliterowy wyraz (a, i, o, u, w, z) nie zostaje na końcu wiersza;
  to samo dla skrótów przed liczbą/nazwą (nr 12, ul. Posag, pl. Czerwca, r.) i liczb przed jednostką,
- wdowa: ostatni wyraz akapitu, nagłówka, punktu listy i podpisu nie zostaje sam
  w ostatnim wierszu (sklejamy go z poprzednim).

Zmieniany jest wyłącznie tekst między znacznikami; atrybuty, <script>, <style>
i <pre> zostają nietknięte.
"""
import re

NBSP = " "

_TAG = re.compile(r"(<[^>]+>)")
_RAW_OPEN = re.compile(r"<(script|style|pre|textarea)\b", re.I)
_RAW_CLOSE = re.compile(r"</(script|style|pre|textarea)\s*>", re.I)
_BLOCK_END = re.compile(r"</(p|li|h1|h2|h3|h4|figcaption|blockquote|dd)\s*>", re.I)

# jednoliterowe spójniki i przyimki (także po nawiasie/cudzysłowie)
_ORPHAN = re.compile(r"(?<![\w&;])([aiouwzAIOUWZ]) (?=\S)")
# skróty i liczby, których nie rozdzielamy od tego, co po nich
_ABBR = re.compile(r"(?<!\w)(nr|Nr|ul\.|al\.|Al\.|pl\.|os\.|ok\.|tj\.|np\.|św\.|im\.|dz\.|poz\.|art\.|ust\.|pkt|§) (?=\S)")
_NUM_UNIT = re.compile(r"(\d) (?=(r\.|roku|zł|tys\.|mln|m|km|m2|m²|%|dni|lat|pism|pozycji)(?!\w))")
_WIDOW = re.compile(r"(\S) (\S{1,14})(\s*)$")


def text(value: str) -> str:
    """Sieroty i skróty w zwykłym tekście (bez wdów)."""
    value = _ORPHAN.sub(r"\1" + NBSP, value)
    value = _ORPHAN.sub(r"\1" + NBSP, value)   # drugi raz: "i w domu" -> oba
    value = _ABBR.sub(r"\1" + NBSP, value)
    return _NUM_UNIT.sub(r"\1" + NBSP, value)


def html(document: str) -> str:
    parts = _TAG.split(document)
    raw = False
    for i, part in enumerate(parts):
        if i % 2:   # znacznik
            if _RAW_OPEN.match(part):
                raw = True
            elif _RAW_CLOSE.match(part):
                raw = False
            continue
        if raw or not part.strip():
            continue
        part = text(part)
        # wdowa: tekst bezpośrednio przed zamknięciem bloku, jeśli ma kilka wyrazów
        nxt = parts[i + 1] if i + 1 < len(parts) else ""
        if _BLOCK_END.match(nxt) and len(part.split()) >= 4:
            part = _WIDOW.sub(r"\1" + NBSP + r"\2\3", part)
        parts[i] = part
    return "".join(parts)
