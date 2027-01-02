"""Lokalizacja pism na mapie: wzmianki o miejscach -> punkty w Warszawie.

Dwa etapy:
1. ``extract_mentions`` - co pismo wymienia (model językowy, a bez niego słownik ulic),
   zapisywane w dokumencie jako ``lok_wzmianki`` (model wołamy raz na dokument);
2. ``resolve`` - deterministyczne zamienienie wzmianek na współrzędne z gazetteera
   (powtarzane przy każdym przebiegu, więc poprawki słowników działają od razu).

Reguły:
- punkt musi leżeć w Warszawie; wyjątek: ulice z config.STREETS_OUTSIDE_OK
  (Połczyńska, Gierdziejewskiego) do config.BORDER_TOLERANCE_M od granicy,
- adres -> punkt adresowy (brak numeru w OSM -> najbliższy numer tej samej parzystości),
- sama ulica -> punkt w połowie długości jej odcinka w Warszawie (dla wyjątków:
  odcinka przy granicy), leżący na osi ulicy,
- skrzyżowanie -> przecięcie osi dwóch ulic,
- brak adresu i miejsca -> brak punktu (dokument nie trafia na mapę).
"""
import difflib
import hashlib
import math
import re
import unicodedata

import yaml

from . import config, llm

_LAT0 = 52.23
_KX = 111320.0 * math.cos(math.radians(_LAT0))
_KY = 110540.0

STREET_MARKERS = {
    "ul", "ulica", "ulicy", "ulice", "ulic", "ulicach",
    "al", "aleja", "alei", "aleje", "alejach", "alej",
    "pl", "plac", "placu", "placem", "rondo", "ronda", "rondzie",
    "skrzyzowanie", "skrzyzowaniu", "skrzyzowania", "skwer", "skweru",
}
_PREFIXES = {"ul", "ulica", "al", "aleja", "aleje", "alei"}
# numery władców w nazwach z OSM ("Henryka I Brodatego"); w pismach zwykle pomijane
_ROMAN = {"i", "ii", "iii", "iv", "v", "vi"}
# słowa, po których dwie ulice oznaczają skrzyżowanie ("na rogu ul. X i ul. Y")
_CROSSING_CUE = re.compile(r"skrzyzowan|\brogu\b|\bnaroznik")
# placówki z numerem: "Szkole Podstawowej nr 11", "SP 409", "Przedszkolu nr 5"
_NUMBERED_PLACE = re.compile(
    r"\b(szkol\w* podstawow\w*|sp|przedszkol\w*|liceum|lo|zlob\w*)\s+(?:nr\s+|numer\s+)?(\d{1,3})\b")
# rodzaje obiektów z OSM, których nazwy słownik szuka w tekście (bez sklepów, banków, lokali)
_DICTIONARY_OBJECT_KINDS = {
    "amenity=school", "amenity=kindergarten", "amenity=library", "amenity=community_centre",
    "amenity=arts_centre", "amenity=townhall", "amenity=clinic", "amenity=post_office",
    "amenity=fire_station", "amenity=place_of_worship", "leisure=park", "leisure=sports_centre",
    "leisure=pitch", "landuse=recreation_ground", "landuse=cemetery", "railway=halt", "railway=station",
    "amenity=hospital", "amenity=university", "amenity=theatre", "amenity=marketplace", "leisure=stadium",
    "leisure=nature_reserve", "tourism=museum", "tourism=zoo", "amenity=social_facility",
}


# --------------------------------------------------------------- tekst ------

def normalize(text: str) -> str:
    decomposed = unicodedata.normalize("NFKD", (text or "").lower().replace("ł", "l"))
    plain = "".join(ch for ch in decomposed if not unicodedata.combining(ch))
    return " ".join(re.sub(r"[^a-z0-9]+", " ", plain).split())


def street_key(name: str) -> str:
    """Klucz nazwy ulicy: bez 'ul.'/'al.', 'pl.' -> 'plac', bez 'r'/'roku' na końcu."""
    tokens = normalize(name).split()
    while tokens and tokens[0] in _PREFIXES:
        tokens = tokens[1:]
    tokens = ["plac" if t == "pl" else t for t in tokens]
    while tokens and tokens[-1] in ("r", "roku"):
        tokens = tokens[:-1]
    return " ".join(tokens)


def _inflected(key: str) -> list:
    """Dopełniacz/miejscownik ulic przymiotnikowych: 'giserska' -> 'giserskiej', 'kolorowa' -> 'kolorowej'."""
    tokens = key.split()
    if not tokens or len(tokens[-1]) < 5 or not tokens[-1].endswith("a"):
        return []
    head, last = tokens[:-1], tokens[-1]
    ending = "iej" if last.endswith(("ka", "ga")) else "ej"
    return [" ".join(head + [last[:-1] + ending])]


def token_match(text_token: str, name_token: str) -> bool:
    """Słowo z pisma pasuje do słowa nazwy mimo odmiany ("Regulskiej" ~ "Regulska")."""
    if text_token == name_token:
        return True
    if text_token.isdigit() or name_token.isdigit() or len(name_token) <= 4:
        return False
    prefix = 0
    for a, b in zip(text_token, name_token):
        if a != b:
            break
        prefix += 1
    return prefix >= max(4, len(name_token) - 3) and abs(len(text_token) - len(name_token)) <= 4


def number_key(raw: str) -> str:
    return re.sub(r"\s+", "", (raw or "").lower()).split("/")[0]


def _number_int(raw: str):
    match = re.match(r"\d+", number_key(raw))
    return int(match.group(0)) if match else None


# ------------------------------------------------------------ geometria ------

def to_xy(lon: float, lat: float):
    return ((lon - 21.01) * _KX, (lat - _LAT0) * _KY)


def to_lonlat(x: float, y: float):
    return (x / _KX + 21.01, y / _KY + _LAT0)


def _point_in_rings(x: float, y: float, rings_xy: list) -> bool:
    inside = False
    for ring in rings_xy:
        for index in range(len(ring) - 1):
            (x1, y1), (x2, y2) = ring[index], ring[index + 1]
            if (y1 > y) != (y2 > y):
                cross = x1 + (y - y1) * (x2 - x1) / (y2 - y1)
                if cross > x:
                    inside = not inside
    return inside


def _bbox(rings_xy: list):
    xs = [p[0] for ring in rings_xy for p in ring]
    ys = [p[1] for ring in rings_xy for p in ring]
    return (min(xs), min(ys), max(xs), max(ys)) if xs else (0, 0, 0, 0)


def _in_bbox(xy, box) -> bool:
    return box[0] <= xy[0] <= box[2] and box[1] <= xy[1] <= box[3]


def _dist_point_segment(px, py, ax, ay, bx, by) -> float:
    dx, dy = bx - ax, by - ay
    length2 = dx * dx + dy * dy
    if length2 == 0:
        return math.hypot(px - ax, py - ay)
    t = max(0.0, min(1.0, ((px - ax) * dx + (py - ay) * dy) / length2))
    return math.hypot(px - (ax + t * dx), py - (ay + t * dy))


def _segment_intersection(a, b, c, d):
    (x1, y1), (x2, y2), (x3, y3), (x4, y4) = a, b, c, d
    denominator = (x1 - x2) * (y3 - y4) - (y1 - y2) * (x3 - x4)
    if abs(denominator) < 1e-9:
        return None
    t = ((x1 - x3) * (y3 - y4) - (y1 - y3) * (x3 - x4)) / denominator
    u = -((x1 - x2) * (y1 - y3) - (y1 - y2) * (x1 - x3)) / denominator
    if -1e-6 <= t <= 1 + 1e-6 and -1e-6 <= u <= 1 + 1e-6:
        return (x1 + t * (x2 - x1), y1 + t * (y2 - y1))
    return None


def _closest_points(a, b, c, d):
    """Najbliższe sobie punkty dwóch odcinków (gdy się nie przecinają)."""
    best = None
    for point, (s1, s2) in ((a, (c, d)), (b, (c, d)), (c, (a, b)), (d, (a, b))):
        px, py = point
        dx, dy = s2[0] - s1[0], s2[1] - s1[1]
        length2 = dx * dx + dy * dy or 1e-9
        t = max(0.0, min(1.0, ((px - s1[0]) * dx + (py - s1[1]) * dy) / length2))
        qx, qy = s1[0] + t * dx, s1[1] + t * dy
        distance = math.hypot(px - qx, py - qy)
        if best is None or distance < best[0]:
            best = (distance, ((px + qx) / 2, (py + qy) / 2))
    return best


# -------------------------------------------------------------- indeks ------

# Wesoła ma wiele ulic o nazwach takich samych jak w innych dzielnicach (Kościuszki,
# Cierlicka, Regulska...). Reguła: jeśli pismo nie wspomina wprost o Wesołej, ulica
# nie jest w Wesołej - bierzemy odcinki spoza tej dzielnicy.
AMBIGUOUS_DUPLICATE_MSI = ("Wesoła",)


class Gazetteer:
    def __init__(self, data: dict, places_cfg: dict = None):
        self.version = data.get("wersja", "?")
        self.rings = [[to_xy(lon, lat) for lon, lat in ring] for ring in data.get("granica", [])]
        self.boundary_segments = [(ring[i], ring[i + 1]) for ring in self.rings for i in range(len(ring) - 1)]
        self.exceptions = [street_key(name) for name in config.STREETS_OUTSIDE_OK]

        self.streets = {}          # klucz -> {"nazwa", "linie": [[(x, y), ...]]}
        for name, lines in (data.get("ulice") or {}).items():
            key = street_key(name)
            entry = self.streets.setdefault(key, {"nazwa": name, "linie": []})
            entry["linie"].extend([[to_xy(lon, lat) for lon, lat in line] for line in lines])
        self._street_keys = list(self.streets)
        # do dopasowania końcówki: bez numerów władców ("henryka i brodatego" -> "henryka brodatego")
        self._match_tokens = {}
        for key in self._street_keys:
            tokens = key.split()
            stripped = [t for index, t in enumerate(tokens) if not (0 < index < len(tokens) - 1 and t in _ROMAN)]
            self._match_tokens[key] = stripped
        # formy odmienione do dopasowania przybliżonego: pisma piszą "ul. Gieserskiej" (literówka
        # w dopełniaczu), a OSM ma "Giserska" - porównujemy literówkę z "giserskiej", nie z "giserska"
        self._fuzzy_forms = {}
        for key in self._street_keys:
            self._fuzzy_forms.setdefault(key, key)
            for form in _inflected(key):
                self._fuzzy_forms.setdefault(form, key)

        self.addresses = {}       # (klucz ulicy, numer) -> (x, y)
        self.numbers = {}          # klucz ulicy -> [(int, numer, (x, y))]
        for address in data.get("adresy") or []:
            key = street_key(address["ulica"])
            point = to_xy(address["lon"], address["lat"])
            self.addresses[(key, number_key(address["numer"]))] = point
            value = _number_int(address["numer"])
            if value is not None:
                self.numbers.setdefault(key, []).append((value, address["numer"], point))

        self.objects = []
        for item in data.get("obiekty") or []:
            self.objects.append(dict(item, klucz=normalize(item["nazwa"]),
                                     xy=to_xy(item["lon"], item["lat"])))
        self.areas = [dict(item, klucz=normalize(item["nazwa"]), xy=to_xy(item["lon"], item["lat"]))
                      for item in data.get("osiedla") or []]

        places_cfg = places_cfg or {}
        self.manual = []
        for item in places_cfg.get("miejsca") or []:
            names = [item.get("nazwa", "")] + list(item.get("aliasy") or [])
            self.manual.append(dict(item, klucze=[normalize(n) for n in names if n]))
        self.skip = [(street_key(s.get("ulica", "")), number_key(str(s.get("numer", ""))))
                     for s in places_cfg.get("pomijaj") or []]

        self._midpoints = {}
        self._segments_cache = {}
        self._msi_street_cache = {}
        self.msi = [(name, [[to_xy(lon, lat) for lon, lat in ring] for ring in rings])
                    for name, rings in (data.get("msi") or {}).items()]
        # prostokąty otaczające: szybkie odrzucenie dzielnic, w których punkt na pewno nie leży
        self._msi_bbox = {name: _bbox(rings) for name, rings in self.msi}
        self._bbox = _bbox(self.rings) if self.rings else None

    # ---- dzielnice (pole "msi")

    def msi_at(self, xy, hints=()):
        key = (round(xy[0], 1), round(xy[1], 1), tuple(hints))
        cache = self.__dict__.setdefault("_msi_at_cache", {})
        if key not in cache:
            cache[key] = self._msi_at(xy, hints)
        return cache[key]

    def _msi_at(self, xy, hints=()):
        """Dzielnica ("msi"), w której leży punkt; tuż za granicą miasta - najbliższa.

        hints - obszary wskazane w tekście/nazwie miejsca: punkt leżący przy granicy
        obszarów (np. stacja na torach między Czechowicami a Niedźwiadkiem) trafia
        do wskazanego obszaru, jeśli ten jest nie dalej niż config.MSI_HINT_M.
        """
        if not self.msi:
            return None
        for name, rings in self.msi:
            if name in hints and min(_dist_point_segment(xy[0], xy[1], r[i][0], r[i][1], r[i + 1][0], r[i + 1][1])
                                     for r in rings for i in range(len(r) - 1)) <= config.MSI_HINT_M:
                return name
        for name, rings in self.msi:
            if _in_bbox(xy, self._msi_bbox[name]) and _point_in_rings(xy[0], xy[1], rings):
                return name
        best = min(self.msi, key=lambda item: min(
            _dist_point_segment(xy[0], xy[1], r[i][0], r[i][1], r[i + 1][0], r[i + 1][1])
            for r in item[1] for i in range(len(r) - 1)))
        return best[0]

    def msi_for_street(self, key: str, exclude_msi=()) -> list:
        """Dzielnice, przez które biegnie ulica (wg udziału długości w mieście)."""

        cache_key = (key, tuple(exclude_msi))
        if cache_key not in self._msi_street_cache:
            self._msi_street_cache[cache_key] = self._msi_for_street(key, exclude_msi)
        return list(self._msi_street_cache[cache_key])

    def _msi_for_street(self, key: str, exclude_msi=()) -> list:
        shares = {}
        for a, b in self.relevant_segments(key, exclude_msi=exclude_msi):
            name = self.msi_at(((a[0] + b[0]) / 2, (a[1] + b[1]) / 2))
            if name:
                shares[name] = shares.get(name, 0.0) + math.hypot(b[0] - a[0], b[1] - a[1])
        total = sum(shares.values())
        if not total:
            return []
        top = max(shares, key=shares.get)
        return [name for name, length in shares.items()
                if name == top or length / total >= config.MSI_STREET_SHARE]

    def msi_for_crossing(self, label: str):
        """Obszar MSI przypisany w config.MSI_CROSSINGS skrzyżowaniu "Ulica A / Ulica B" (albo None)."""
        names = [street_key(part).split() for part in (label or "").split(" / ")]
        if len(names) != 2 or not all(names):
            return None
        for item in config.MSI_CROSSINGS:
            wanted = [street_key(name).split()[-1] for name in item["ulice"]]
            for first, second in (wanted, wanted[::-1]):
                if token_match(names[0][-1], first) and token_match(names[1][-1], second):
                    return item["msi"]
        return None

    def msi_by_name(self, name: str):
        """Nazwa dzielnicy z pisma ("Pradze-Południe", "dzielnica Wola") -> nazwa z OSM albo None."""
        wanted = normalize(name)
        for prefix in ("dzielnica ", "dzielnicy ", "dzielnicach "):
            if wanted.startswith(prefix):
                wanted = wanted[len(prefix):]
        if not wanted:
            return None
        for msi_name, _ in self.msi:
            if wanted == normalize(msi_name):
                return msi_name
        tokens = wanted.split()
        for msi_name, _ in self.msi:
            key = normalize(msi_name).split()
            if len(key) == len(tokens) and all(_stem_match(a, b) and a[:3] == b[:3] for a, b in zip(tokens, key)):
                return msi_name
        return None

    def msi_names_in(self, text: str) -> list:
        """Dzielnice wymienione w tekście (rdzeń nazwy jako początek słowa)."""
        plain = " %s " % normalize(text)
        found = []
        for name, _ in self.msi:
            key = normalize(name)
            stem = key if len(key) <= 6 else key[:-2]
            if " %s" % stem in plain:
                found.append(name)
        return found

    def msi_for_points(self, points: list, hints=(), exclude_msi=()) -> list:
        found = []
        # gdy pismo wskazuje konkretne miejsce (obiekt, adres, skrzyżowanie), obszar wynika
        # z niego; sama ulica ("od strony ul. X") nie dokłada obszarów, przez które biegnie
        precise = any(p.get("precyzja") not in ("ulica", "obszar") for p in points)
        for point in points:
            names = []
            if point.get("precyzja") == "ulica" and precise:
                continue
            if point.get("precyzja") == "ulica":
                key = self.match_street(point.get("nazwa") or "")
                names = self.msi_for_street(key, exclude_msi=exclude_msi) if key else []
            elif point.get("precyzja") == "obszar":
                names = [self.msi_by_name(point.get("nazwa") or "")]
            elif point.get("precyzja") == "skrzyzowanie":
                names = [self.msi_for_crossing(point.get("nazwa") or "")]
            if not any(names):
                point_hints = list(hints) + self.msi_names_in(point.get("nazwa") or "")
                names = [self.msi_at(to_xy(point["lon"], point["lat"]), point_hints)]
            found.extend(name for name in names if name and name not in found)
        order = {name: index for index, name in enumerate(config.MSI_ORDER)}
        return sorted(found, key=lambda name: order.get(name, 99))

    # ---- granica

    def inside(self, xy) -> bool:
        return bool(self.rings) and _in_bbox(xy, self._bbox) and _point_in_rings(xy[0], xy[1], self.rings)

    def distance_to_border(self, xy) -> float:
        if not self.boundary_segments:
            return float("inf")
        return min(_dist_point_segment(xy[0], xy[1], a[0], a[1], b[0], b[1])
                   for a, b in self.boundary_segments)

    def is_exception(self, key: str) -> bool:
        """Czy ulica to wyjątek (Połczyńska, Gierdziejewskiego - także z imieniem w nazwie)."""
        tokens = (key or "").split()
        if not tokens:
            return False
        return any(token_match(tokens[-1], exception.split()[-1]) for exception in self.exceptions)

    def allowed(self, xy, streets=(), tolerance=None) -> bool:
        if self.inside(xy):
            return True
        if any(self.is_exception(key) for key in streets if key):
            limit = config.BORDER_TOLERANCE_M if tolerance is None else tolerance
            return self.distance_to_border(xy) <= limit
        return False

    def crossing_tolerance(self, key1: str, key2: str):
        """Skrzyżowanie dwóch ulic-wyjątków (Gierdziejewskiego/Połczyńska) może leżeć dalej za granicą."""
        if self.is_exception(key1) and self.is_exception(key2):
            return config.CROSSING_TOLERANCE_M
        return None

    # ---- ulice

    def match_street(self, name: str, *, strict: bool = False):
        """Nazwa z pisma -> klucz ulicy z gazetteera (albo None).

        strict=True (skanowanie tekstu): tylko dopasowanie całej frazy do końcówki nazwy,
        bez zgadywania po samym nazwisku i bez dopasowania przybliżonego.
        """
        key = street_key(name)
        if not key:
            return None
        if key in self.streets:
            return key
        # Skróty pełnych nazw, zanim dopasowanie końcówki zgubi ich sens.
        aliases = {
            "bitwy warszawskiej": "bitwy warszawskiej 1920",
            "zielona ges": "zielonej gesi",
            "doliny sluzewieckiej": "dolina sluzewiecka",
            "dolinie sluzewieckiej": "dolina sluzewiecka",
        }
        if key in aliases:
            target = aliases[key]
            return target if target in self.streets else None
        tokens = key.split()
        found = self._tail_match(tokens)
        if strict:
            return found
        if found is None and len(tokens) > 1 and not tokens[-1].startswith("warszawsk"):
            found = self._tail_match(tokens[-1:])  # "gen. Sosnkowskiego" -> "Sosnkowskiego"
        if found is not None:
            return found
        # przybliżone: najlepsza forma (mianownik albo odmiana) dla każdej ulicy, potem jak dotąd:
        # jedna kandydatka albo wyraźnie lepsza od drugiej
        best = {}
        for form in difflib.get_close_matches(key, list(self._fuzzy_forms), n=6, cutoff=0.84):
            street = self._fuzzy_forms[form]
            ratio = difflib.SequenceMatcher(None, key, form).ratio()
            best[street] = max(ratio, best.get(street, 0.0))
        ranked = sorted(best.items(), key=lambda item: item[1], reverse=True)
        if len(ranked) == 1 or (len(ranked) >= 2 and ranked[0][1] - ranked[1][1] > 0.05):
            return ranked[0][0]
        return None

    def _tail_match(self, tokens: list):
        """Nazwa z pisma = końcówka nazwy z OSM ("Brodatego" ~ "Henryka Brodatego").

        Inicjał imienia pasuje do imienia ("H. Brodatego" ~ "Henryka I Brodatego"),
        ale nie jako ostatnie słowo frazy (wtedy to raczej spójnik "i").
        """
        def matches(index, a, b):
            if len(a) == 1 and a.isalpha() and index < len(tokens) - 1:
                return b.startswith(a) and len(b) > 1
            return token_match(a, b)

        scored = []
        for key in self._street_keys:
            name_tokens = self._match_tokens.get(key) or key.split()
            if len(name_tokens) < len(tokens):
                continue
            tail = name_tokens[-len(tokens):]
            if all(matches(index, a, b) for index, (a, b) in enumerate(zip(tokens, tail))):
                exact = sum(1 for a, b in zip(tokens, tail) if a == b)
                scored.append(((exact, -(len(name_tokens) - len(tokens))), key))
        if not scored:
            return None
        scored.sort(reverse=True)
        if len(scored) == 1 or scored[0][0] > scored[1][0]:
            return scored[0][1]
        return None

    def relevant_segments(self, key: str, tolerance=None, exclude_msi=()) -> list:
        """Odcinki ulicy w Warszawie (dla wyjątków: także tuż za granicą)."""
        cache_key = (key, tolerance, tuple(exclude_msi))
        if cache_key not in self._segments_cache:
            self._segments_cache[cache_key] = self._relevant_segments(key, tolerance, exclude_msi)
        return self._segments_cache[cache_key]

    def _relevant_segments(self, key: str, tolerance=None, exclude_msi=()) -> list:
        segments = []
        for line in self.streets.get(key, {}).get("linie", []):
            for index in range(len(line) - 1):
                a, b = line[index], line[index + 1]
                middle = ((a[0] + b[0]) / 2, (a[1] + b[1]) / 2)
                if not self.allowed(middle, (key,), tolerance):
                    continue
                # reguła dzielnic z duplikatami nazw ulic (Wesoła): bez wzmianki w piśmie
                # odcinki w tej dzielnicy nie biorą udziału w wyborze punktu
                if exclude_msi and self.msi_at(middle) in exclude_msi:
                    continue
                segments.append((a, b))
        return segments

    def street_midpoint(self, key: str, exclude_msi=()):
        """Punkt w połowie długości ulicy (na jej osi)."""
        cache_key = (key, tuple(exclude_msi))
        if cache_key in self._midpoints:
            return self._midpoints[cache_key]
        segments = self.relevant_segments(key, exclude_msi=exclude_msi)
        result = None
        if segments:
            # porządkujemy odcinki wzdłuż głównego kierunku ulicy
            xs = [p[0] for s in segments for p in s]
            ys = [p[1] for s in segments for p in s]
            horizontal = (max(xs) - min(xs)) >= (max(ys) - min(ys))

            def along(segment):
                a, b = segment
                return (a[0] + b[0]) / 2 if horizontal else (a[1] + b[1]) / 2
            ordered = sorted(segments, key=along)
            lengths = [math.hypot(b[0] - a[0], b[1] - a[1]) for a, b in ordered]
            half = sum(lengths) / 2
            walked = 0.0
            for (a, b), length in zip(ordered, lengths):
                if walked + length >= half and length > 0:
                    t = (half - walked) / length
                    result = (a[0] + t * (b[0] - a[0]), a[1] + t * (b[1] - a[1]))
                    break
                walked += length
            if result is None:
                result = ordered[-1][1]
        self._midpoints[cache_key] = result
        return result

    def intersection(self, key1: str, key2: str, exclude_msi=()):
        tolerance = self.crossing_tolerance(key1, key2)
        first, second = (self.relevant_segments(key1, tolerance, exclude_msi),
                         self.relevant_segments(key2, tolerance, exclude_msi))
        best = None
        for a, b in first:
            for c, d in second:
                hit = _segment_intersection(a, b, c, d)
                if hit is not None:
                    return hit
                approach = _closest_points(a, b, c, d)
                if best is None or approach[0] < best[0]:
                    best = approach
        if best is not None and best[0] <= 60:
            return best[1]
        return None

    def address(self, key: str, number: str, exclude_msi=()):
        """(punkt, dokladny?) dla ulicy i numeru."""
        exact = self.addresses.get((key, number_key(number)))
        if exact and not (exclude_msi and self.msi_at(exact) in exclude_msi):
            return exact, True
        value = _number_int(number)
        if value is None:
            return None, False
        same_parity = [n for n in self.numbers.get(key, [])
                       if n[0] % 2 == value % 2
                       and not (exclude_msi and self.msi_at(n[2]) in exclude_msi)]
        if not same_parity:
            return None, False
        nearest = min(same_parity, key=lambda n: abs(n[0] - value))
        if abs(nearest[0] - value) <= 6:
            return nearest[2], False
        return None, False

    def is_skipped(self, key: str, number: str) -> bool:
        return (key, number_key(number)) in self.skip

    # ---- obiekty i osiedla

    def allows_object(self, item, streets=()):
        """Wyjątek graniczny ustawia wyłącznie redakcja w config/miejsca.yml."""
        return self.allowed(item["xy"], streets) or (
            "klucze" in item and item.get("tolerancja_granicy_m", 0) > 0
            and self.distance_to_border(item["xy"]) <= item["tolerancja_granicy_m"])

    def match_object(self, name: str):
        key = normalize(name)
        if not key:
            return None
        for item in self.manual:
            if key in item["klucze"] or any(f" {k} " in f" {key} " for k in item["klucze"] if len(k) >= 6):
                return item
        number = re.search(r"\b(?:nr|numer)?\s*(\d{1,3})\b", key)
        school_like = re.search(r"\b(sp|szkol\w*|przedszkol\w*|liceum|lo|zlob\w*|technikum|zespol)\b", key)
        if school_like and number:
            kind = school_like.group(1)
            wanted = ("szkola podstawowa" if kind in ("sp",) or kind.startswith("szkol") else
                      "przedszkole" if kind.startswith("przedszkol") else
                      "liceum" if kind in ("lo", "liceum") else kind[:5])
            for item in self.objects:
                if wanted in item["klucz"] and re.search(r"\bnr\s*%s\b" % number.group(1), item["klucz"]):
                    return item
        exact = [item for item in self.objects if item["klucz"] == key]
        if exact:
            return exact[0]
        # "przystanek Regulska 01" zawiera nazwę obiektu "Regulska 01" (całe słowa)
        contained = [item for item in self.objects
                     if len(item["klucz"]) >= 8 and (" %s " % item["klucz"]) in (" %s " % key)
                     and item["klucz"] not in {"warszawska", "przychodnia", "przedszkole", "biblioteka"}]
        if contained:
            return max(contained, key=lambda item: len(item["klucz"]))
        digits = set(re.findall(r"\d+", key))
        names = [item["klucz"] for item in self.objects
                 if set(re.findall(r"\d+", item["klucz"])) == digits]  # "nr 4" nigdy nie trafi w "nr 14"
        close = difflib.get_close_matches(key, names, n=1, cutoff=0.86)
        if close:
            return next(item for item in self.objects if item["klucz"] == close[0])
        return None

    def match_area(self, name: str):
        key = normalize(name)
        for prefix in ("osiedle ", "osiedlu ", "osiedla ", "os "):
            if key.startswith(prefix) and len(key) > len(prefix) + 3:
                key = key[len(prefix):]
        if not key:
            return None
        exact = [item for item in self.areas if item["klucz"] == key]
        if exact:
            # obszar MSI (granice z OSM) przed punktem place=*
            return sorted(exact, key=lambda item: not item.get("msi"))[0]
        tokens = key.split()
        for item in sorted(self.areas, key=lambda item: not item.get("msi")):
            name_tokens = item["klucz"].split()
            if len(name_tokens) == len(tokens) and len(key) >= 5 and all(
                    token_match(a, b) or (a == b) for a, b in zip(tokens, name_tokens)):
                return item
        return None

    def roundabout_center(self, name: str):
        """Środek ronda jako punkt: rondo w OSM to pętla, a w słowniku ulica "Rondo ...".

        Zwraca ((x, y), nazwa) albo None. Środek = środek prostokąta obejmującego
        wszystkie linie ronda (działa też przy pętli podzielonej na segmenty).
        """
        key = normalize(name)
        if not key.startswith("rondo"):
            return None
        rondo_keys = [k for k in self._street_keys if k.startswith("rondo")]
        if key in rondo_keys:
            street = key
        else:
            # "rondo daszynskiego" -> "rondo ignacego daszynskiego"; wszystkie słowa
            # wzmianki muszą być w nazwie ronda (inaczej "jana kazimierza" złapie
            # "kazimierza pelczara")
            wanted = [t for t in key.split()[1:] if t]
            if not wanted:
                return None
            matches = [k for k in rondo_keys if all(t in k.split() for t in wanted)]
            if not matches:
                return None
            street = max(matches, key=lambda k: difflib.SequenceMatcher(None, key, k).ratio())
        pts = [p for line in self.streets[street]["linie"] for p in line]
        if len(pts) < 3:
            return None
        xs = [p[0] for p in pts]
        ys = [p[1] for p in pts]
        return ((min(xs) + max(xs)) / 2.0, (min(ys) + max(ys)) / 2.0), self.streets[street]["nazwa"]


def load_places_cfg() -> dict:
    if not config.MIEJSCA_PATH.exists():
        return {}
    with open(config.MIEJSCA_PATH, encoding="utf-8") as handle:
        return yaml.safe_load(handle) or {}


# ------------------------------------------------------- wzmianki z tekstu ---

# Nagłówek każdego pisma radnego zawiera adres do korespondencji (Al. Jerozolimskie 44)
# i siedzibę (pl. Defilad 1, pl. Bankowy 3/5, ul. Senatorska) - model potrafi to wziąć
# za miejsce sprawy. Te linijki usuwamy z tekstu przed wysyłką do modelu, a przy
# rozwiązywaniu wzmianek odrzucamy wzmianki bez oparcia w treści poza nagłówkiem.
_LETTERHEAD_LINE = re.compile(
    r"adres do korespondencji|jerozolimskie\s*44|defilad\s*1\b|bankowy\s*3\s*/?\s*5|"
    r"senatorska\s*\d|00-024\s*warszawa|00-901\s*warszawa",
    re.IGNORECASE,
)


def strip_letterhead(text: str) -> str:
    return "\n".join(line for line in (text or "").splitlines() if not _LETTERHEAD_LINE.search(line))


def _tokens_in(text: str, tokens: set) -> bool:
    return all(any(_stem_match(token, word) for word in tokens) for token in text.split())


def filter_letterhead_mentions(document: dict, mentions: list) -> list:
    """Odrzuca wzmianki, których nazwa występuje w piśmie tylko w linijkach nagłówka.

    Nagłówek każdego pisma zawiera adres do korespondencji (Al. Jerozolimskie 44) -
    model potrafi go wziąć za miejsce sprawy. Wzmianka bez śladu w pełnym tekście
    zostaje (model mógł sparafrazować); wzmianka oparta tylko o nagłówek znika.
    """

    raw = set(normalize((document.get("temat") or "") + "\n" + (document.get("tresc") or "")).split())
    stripped = set(normalize((document.get("temat") or "") + "\n"
                            + strip_letterhead(document.get("tresc") or "")).split())
    kept = []
    for mention in mentions:
        kind = normalize(mention.get("rodzaj") or "")
        if kind in ("ulica", "adres", "skrzyzowanie"):
            # ulica musi mieć choć jeden człon nazwy w treści poza nagłówkiem;
            # sama obecność w nagłówku (lub w przykładzie w promptcie) nie wystarczy
            streets = [street_key(mention.get(field) or "") for field in ("ulica", "ulica2") if mention.get(field)]
            supported = any(any(any(_stem_match(token, word) for word in stripped)
                                for token in street.split()) for street in streets)
            if streets and not supported:
                continue
        else:
            names = [normalize(mention.get(field) or "") for field in ("nazwa", "ulica") if mention.get(field)]
            artifact = (any(_tokens_in(name, raw) for name in names)
                        and not any(_tokens_in(name, stripped) for name in names))
            if artifact:
                continue
        kept.append(mention)
    return kept


_LLM_PROMPT = """Jesteś asystentem, który zaznacza na mapie sprawy z pism radnych Rady m.st. Warszawy.
Wypisz miejsca w Warszawie, KTÓRYCH DOTYCZY SPRAWA opisana w piśmie.

Zasady:
- pomiń adresy z nagłówków, stopek i pieczątek (Rada m.st. Warszawy, Biuro Rady, Urząd m.st. Warszawy, plac Bankowy 3/5, ul. Senatorska, adres radnego, biura radnego, adresata, nadawcy),
- nazwę ulicy podaj tak, jak na tabliczce, w mianowniku, bez "ul."/"al." (np. "Marszałkowska", "Aleje Jerozolimskie", "Plac Zbawiciela", "Księcia Janusza"),
- rodzaje:
  "adres"        - ulica + numer budynku,
  "skrzyzowanie" - dwie ulice (ulica, ulica2),
  "ulica"        - sama ulica bez numeru (także odcinek ulicy),
  "obiekt"       - nazwana placówka lub obiekt (szkoła, przedszkole, szpital, park, ośrodek kultury, przystanek, stacja metra, most, targowisko) - podaj nazwę, a jeśli w piśmie jest, także ulicę i numer,
  "obszar"       - osiedle albo część dzielnicy (np. Gocław, Tarchomin, Kabaty, Stara Ochota, Saska Kępa),
  "dzielnica"    - cała dzielnica, której dotyczy sprawa, gdy pismo nie wskazuje w niej konkretnego miejsca (np. Bemowo, Praga-Północ) - nazwa w polu "nazwa", w mianowniku,
- jeśli pismo dotyczy całego miasta, spraw ogólnych (budżet, uchwały, regulaminy, kadry, spółki miejskie) albo nie wskazuje żadnego miejsca - zwróć pustą listę,
- najwyżej 5 miejsc, najważniejsze pierwsze; nie zgaduj.

Zwróć TYLKO JSON:
{"miejsca": [{"rodzaj": "adres|skrzyzowanie|ulica|obiekt|obszar|dzielnica", "ulica": "", "numer": "", "ulica2": "", "nazwa": ""}]}

TEMAT: %s

TREŚĆ (OCR):
%s
"""


def mentions_prompt(document: dict) -> str:
    return _LLM_PROMPT % (document.get("temat") or "", strip_letterhead(document.get("tresc") or "")[:7000])


def _mentions_llm(document: dict) -> list:
    return mentions_from_reply(llm.chat_json(mentions_prompt(document), timeout=150))


def apply_mentions(document: dict, parsed: dict) -> None:
    """Wzmianki z odpowiedzi modelu (tryb wsadowy); punkty liczy potem locate() bez modelu."""
    document["lok_wzmianki"] = mentions_from_reply(parsed)
    document["lok_wzmianki_zrodlo"] = "llm"
    document["lok_hash"] = text_hash(document)


def mentions_from_reply(parsed: dict) -> list:
    mentions = []
    for item in (parsed or {}).get("miejsca") or []:
        if not isinstance(item, dict):
            continue
        clean = {k: str(item.get(k) or "").strip() for k in ("rodzaj", "ulica", "numer", "ulica2", "nazwa")}
        if any(clean[k] for k in ("ulica", "ulica2", "nazwa")):
            mentions.append({k: v for k, v in clean.items() if v})
    return mentions[:5]


def _mentions_dictionary(text: str, gaz: Gazetteer) -> list:
    """Bez modelu: ulice poprzedzone 'ul.', 'ulicy', 'al.', 'placu', 'skrzyżowaniu'... + numery."""
    tokens = normalize(text).split()
    mentions = []
    index = 0
    previous_street = None
    while index < len(tokens):
        token = tokens[index]
        marked = token in STREET_MARKERS
        after_conjunction = previous_street is not None and token in ("i", "z", "oraz", "a")
        if not (marked or after_conjunction):
            index += 1
            if index - (previous_street or (0, -10))[1] > 2:
                previous_street = None
            continue
        start = index + 1
        found = None
        for length in (4, 3, 2, 1):
            chunk = " ".join(tokens[start:start + length])
            if not chunk:
                continue
            key = gaz.match_street(chunk, strict=True)
            if key and len(chunk) >= 4:
                found = (key, start + length)
                break
        if not found:
            index += 1
            continue
        key, end = found
        number = None
        lookahead = tokens[end:end + 4]
        if lookahead and re.fullmatch(r"\d{1,3}[a-z]?", lookahead[0]):
            number = lookahead[0]
        else:
            for position, word in enumerate(lookahead[:-1]):
                if word in ("nr", "numer", "numeru", "numerem") and re.fullmatch(r"\d{1,3}[a-z]?", lookahead[position + 1]):
                    number = lookahead[position + 1]
                    break
        context = " ".join(tokens[max(0, index - 10):index + 1])
        if previous_street and after_conjunction and _CROSSING_CUE.search(context):
            mentions.pop()  # zastępujemy samą ulicę skrzyżowaniem
            mentions.append({"rodzaj": "skrzyzowanie", "ulica": previous_street[0], "ulica2": gaz.streets[key]["nazwa"]})
        elif number:
            mentions.append({"rodzaj": "adres", "ulica": gaz.streets[key]["nazwa"], "numer": number})
        else:
            mentions.append({"rodzaj": "ulica", "ulica": gaz.streets[key]["nazwa"]})
        previous_street = (gaz.streets[key]["nazwa"], end)
        index = end
    unique = []
    for mention in mentions:
        if mention not in unique:
            unique.append(mention)
    return unique[:5]


def _stem_match(text_token: str, name_token: str) -> bool:
    """Luźniejsze niż token_match, dla nazw obiektów: "Domem" ~ "Dom", "Szkole" ~ "Szkoła"."""
    if text_token == name_token:
        return True
    if text_token.isdigit() or name_token.isdigit() or len(name_token) < 3:
        return False
    prefix = 0
    for a, b in zip(text_token, name_token):
        if a != b:
            break
        prefix += 1
    return prefix >= max(3, len(name_token) - 3) and abs(len(text_token) - len(name_token)) <= 4


def _contains_name(tokens: list, name_tokens: list) -> bool:
    size = len(name_tokens)
    return any(all(_stem_match(tokens[start + i], name_tokens[i]) for i in range(size))
               for start in range(len(tokens) - size + 1))


def _objects_dictionary(text: str, gaz: Gazetteer) -> list:
    """Bez modelu: placówki z numerem (SP 11), miejsca z config/miejsca.yml i nazwane obiekty z OSM."""
    plain = normalize(text)
    tokens = plain.split()
    # szybkie sito: obiekt może pasować tylko wtedy, gdy początek jego pierwszego słowa jest w tekście
    prefixes = {token[:3] for token in tokens}
    found = []
    for match in _NUMBERED_PLACE.finditer(plain):
        item = gaz.match_object("%s nr %s" % (match.group(1), match.group(2)))
        if item is not None:
            found.append(item["nazwa"])
    for item in gaz.manual:
        if any(len(k) >= 6 and (" %s " % k) in (" %s " % plain) for k in item["klucze"]):
            found.append(item.get("nazwa"))
    for item in gaz.objects:
        name_tokens = item["klucz"].split()
        if (item.get("rodzaj") in _DICTIONARY_OBJECT_KINDS and len(name_tokens) >= 2
                and len(item["klucz"]) >= 8 and all(t[:3] in prefixes for t in name_tokens)
                and _contains_name(tokens, name_tokens)):
            found.append(item["nazwa"])
    unique = []
    for name in found:
        if name and name not in unique:
            unique.append(name)
    # "Warszawa Ursus" w "stacji Warszawa Ursus Niedźwiadek" to część dłuższej nazwy, nie osobne miejsce
    keys = {name: " %s " % normalize(name) for name in unique}
    unique = [name for name in unique
              if not any(other != name and keys[name] in keys[other] for other in unique)]
    return [{"rodzaj": "obiekt", "nazwa": name} for name in unique[:3]]


def _dictionary(text: str, gaz: Gazetteer) -> list:
    return (_mentions_dictionary(text, gaz) + _objects_dictionary(text, gaz))[:5]


def extract_mentions(document: dict, gaz: Gazetteer, *, use_llm: bool) -> tuple:
    """(wzmianki, źródło). Najpierw model, bez niego słownik (temat, potem treść)."""
    if use_llm and llm.available():
        try:
            return _mentions_llm(document), "llm"
        except Exception as error:  # noqa: BLE001 - model zawiódł, słownik jako zapas
            print("  ! lokalizacja LLM %s: %s" % (document.get("id"), error))
    mentions = _dictionary(document.get("temat") or "", gaz)
    if not mentions:
        mentions = _dictionary(document.get("tresc") or "", gaz)
    return mentions, "slownik"


# ------------------------------------------------------------ rozwiązanie ---

def _point(xy, name, precision, source):
    lon, lat = to_lonlat(*xy)
    return {"nazwa": name, "lat": round(lat, 6), "lon": round(lon, 6), "precyzja": precision, "zrodlo": source}


def _named_place_point(name, gaz, source, exclude_msi=()):
    """Punkt dla nazwy, która nie pasuje do swojego rodzaju wzmianki.

    Sprawdzamy kolejno: obiekt (config/miejsca.yml, OSM), osiedle, ulicę (tylko
    ścisła nazwa). Używane, gdy model nazwał miejsce inaczej niż słownik:
    "obszar: Cypel Czerniakowski" -> obiekt OSM; "obiekt: Las Bielański" -> osiedle;
    "ulica: Plac Defilad" -> obiekt; "obiekt: Plac Zbawiciela" -> plac, który
    w OSM jest ulicą.
    """
    if not name:
        return None
    item = gaz.match_object(name)
    if item is not None:
        if "lat" in item and "lon" in item and "xy" not in item:
            item = dict(item, xy=to_xy(item["lon"], item["lat"]))
        if item.get("xy") and gaz.allows_object(item):
            return _point(item["xy"], item["nazwa"], "obiekt", source)
        return None
    rondo = gaz.roundabout_center(name)
    if rondo is not None:
        cxy, rlabel = rondo
        if gaz.allowed(cxy):
            return _point(cxy, rlabel, "obiekt", source)
        return None
    area = gaz.match_area(name)
    if area is not None:
        if gaz.allowed(area["xy"]):
            return _point(area["xy"], area["nazwa"], "obszar", source)
        return None
    street = gaz.match_street(name, strict=True)
    if street:
        xy = gaz.street_midpoint(street, exclude_msi=exclude_msi)
        if xy is not None:
            return _point(xy, gaz.streets[street]["nazwa"], "ulica", source)
    return None


def resolve_mention(mention: dict, gaz: Gazetteer, source: str, exclude_msi=(), *, district=None):
    """Zwraca (punkt albo None, problem albo None)."""
    # model bywa niekonsekwentny: "skrzyżowanie"/"Skrzyzowanie" -> "skrzyzowanie"
    kind = normalize(mention.get("rodzaj") or "") or ("adres" if mention.get("numer") else "ulica")
    # Skarpa Warszawska nie jest ani ulicą Warszawską, ani barem „Warszawska”.
    if re.fullmatch(r"skarp\w* warszawsk\w*", normalize(mention.get("ulica") or mention.get("nazwa") or "")):
        return None, "niejednoznaczny przebieg Skarpy Warszawskiej"
    street = gaz.match_street(mention["ulica"]) if mention.get("ulica") else None
    street2 = gaz.match_street(mention["ulica2"]) if mention.get("ulica2") else None
    label_street = gaz.streets[street]["nazwa"] if street else mention.get("ulica")

    if kind == "dzielnica" or (kind == "obszar" and gaz.msi_by_name(mention.get("nazwa") or "")):
        # cała dzielnica: bez punktu na mapie, tylko do filtra dzielnic (locate -> dzielnice_tekst)
        return None, None

    if kind == "obszar":
        name = mention.get("nazwa") or mention.get("ulica") or ""
        area = gaz.match_area(name)
        if area is not None:
            if not gaz.allowed(area["xy"]):
                return None, "obszar poza Warszawą: %s" % area["nazwa"]
            return _point(area["xy"], area["nazwa"], "obszar", source), None
        # nie jest osiedlem w słowniku: może być obiektem ("Cypel Czerniakowski")
        # albo ulicą ("Mariensztat", "Osiedle Przyjaźń")
        point = _named_place_point(name, gaz, source, exclude_msi)
        if point is not None:
            return point, None
        return None, "nieznany obszar: %s" % name

    if kind == "obiekt" and mention.get("nazwa"):
        item = gaz.match_object(mention["nazwa"])
        # Obiekt dopasowany tylko po fragmencie nazwy w innej dzielnicy
        # nie powinien wygrywać z ulicą podaną wprost (np. plac 53KPP).
        if (item and street and district and item.get("xy")
                and not re.search(r"\b(stacja|przystanek|metro|pkp)\b", normalize(mention["nazwa"]))
                and item["klucz"] != normalize(mention["nazwa"])
                and gaz.msi_at(item["xy"]) != district
                and district in gaz.msi_for_street(street, exclude_msi)):
            item = None
        if item is not None:
            if "lat" in item and "lon" in item and "xy" not in item:
                item = dict(item, xy=to_xy(item["lon"], item["lat"]))
            if item.get("xy") and gaz.allows_object(item, (street_key(item.get("ulica") or ""), street)):
                return _point(item["xy"], item["nazwa"], "obiekt", source), None
        if not street:
            # obiektu nie ma w słowniku: może być osiedlem ("Las Bielański")
            # albo placem zapisanym w OSM jako ulica ("Plac Zbawiciela")
            point = _named_place_point(mention["nazwa"], gaz, source, exclude_msi)
            if point is not None:
                return point, None
            return None, "nieznany obiekt: %s" % mention["nazwa"]
        kind = "adres" if mention.get("numer") else "ulica"

    if mention.get("ulica") and not street:
        # "ulica" z modelu bywa placem/obiektem ("Plac Defilad") albo osiedlem
        point = _named_place_point(mention["ulica"], gaz, source, exclude_msi)
        if point is not None:
            return point, None
        return None, "nieznana ulica (spoza Warszawy?): %s" % mention["ulica"]

    if kind == "skrzyzowanie" and street and street2:
        xy = gaz.intersection(street, street2, exclude_msi=exclude_msi)
        if xy is None:
            # rondo jest w OSM pętlą - osie się nie przecinają; bierzemy środek pętli
            rondo = gaz.roundabout_center(mention.get("ulica2") or "")
            if rondo is None:
                rondo = gaz.roundabout_center(gaz.streets[street2]["nazwa"])
            if rondo is not None:
                cxy, rlabel = rondo
                if gaz.allowed(cxy, (street, street2)):
                    return _point(cxy, rlabel, "obiekt", source), None
            return None, "brak skrzyżowania %s / %s" % (label_street, mention.get("ulica2"))
        if not gaz.allowed(xy, (street, street2), gaz.crossing_tolerance(street, street2)):
            return None, "skrzyżowanie poza Warszawą"
        name = "%s / %s" % (label_street, gaz.streets[street2]["nazwa"])
        return _point(xy, name, "skrzyzowanie", source), None

    if street and mention.get("numer"):
        if gaz.is_skipped(street, mention["numer"]):
            return None, "pominięty adres (nagłówek/urząd): %s %s" % (label_street, mention["numer"])
        xy, exact = gaz.address(street, mention["numer"], exclude_msi=exclude_msi)
        if xy is not None:
            if not gaz.allowed(xy, (street,)):
                return None, "adres poza Warszawą: %s %s" % (label_street, mention["numer"])
            return _point(xy, "%s %s" % (label_street, mention["numer"]),
                          "adres" if exact else "adres_przyblizony", source), None
        kind = "ulica"  # numer nieznany -> połowa ulicy

    if street:
        xy = gaz.street_midpoint(street, exclude_msi=exclude_msi)
        if xy is None:
            return None, "ulica %s nie leży w Warszawie" % label_street
        return _point(xy, label_street, "ulica", source), None

    return None, "wzmianka bez miejsca"


def text_hash(document: dict) -> str:
    raw = (document.get("temat") or "") + "\n" + (document.get("tresc") or "")
    return hashlib.sha1(raw.encode("utf-8")).hexdigest()[:12]


# Niektóre etykiety obiektów OSM powtarzają się w wielu dzielnicach.
# Dla obiektu lokalnego wymagamy jednej pasującej pozycji w granicach dzielnicy.
def _local_object(gaz, district, key, source):
    rings = next((rings for name, rings in gaz.msi if name == district), None)
    if not rings:
        return None
    matches = [item for item in gaz.objects if item["klucz"] == key
               and _point_in_rings(*item["xy"], rings)]
    if len(matches) == 1:
        item = matches[0]
        return _point(item["xy"], item["nazwa"], "obiekt", source)
    return None


def verified_points(document, points, gaz):
    """Weryfikacja również starszych punktów przy budowie stron dzielnic."""
    if document.get("lokalizacja_status") == "reczna" or not points:
        return points
    district = document.get("dzielnica")
    text = normalize((document.get("temat") or "") + "\n" + (document.get("tresc") or ""))
    result = []
    for point in points:
        name = point.get("nazwa")
        source = point.get("zrodlo", "slownik")
        if name == "Warszawska" and re.search(
                r"\b(?:bitwy warszawskiej|cytadel\w* warszawsk\w*|warszawsk\w* wytworn\w* energii)\b", text):
            if not re.search(r"\b(?:ul|ulic[aye]) warszawsk\w*\b", text) and district != "Ursus":
                continue
        if name == "Warszawska" and re.search(r"\bdo warszawy ulic(?:a|y) warszawsk\w*\b", text):
            # Wzmianka o dojeździe spoza miasta nie wskazuje ulicy w Ursusie.
            if not re.search(r"\bursus\w*|\bul warszawsk\w*", text) and "warszawsk" not in normalize(document.get("temat") or ""):
                continue
        if name in ("Urząd Dzielnicy Ursus", "Urząd Dzielnicy Ursynów"):
            if name.endswith("Ursus") and "ursynow" in text and "ursus" not in text:
                continue
            if name.endswith("Ursynów") and "ursus" in text and "ursynow" not in text:
                continue
        if district == "Ursus":
            if name == "Sasanki" and re.search(r"\bhasank\w*\b", text) and "sasank" not in text:
                point = _local_object(gaz, district, "hasanka", source)
        if district == "Ursus" and source == "slownik":
            if name in ("Czerska 1", "Czerska") and "czersk" not in text:
                continue
            if name == "Warszawa 31" and not re.search(r"\b(?:poczta|urzad pocztowy) warszawa 31\b", text):
                continue
            if name == 'stary "Dzik"' and not re.search(r"\bstary dzik\b", text):
                continue
            if name == "Dom Kultur" and "brzesk" not in text and "prag" not in text:
                continue
            if name in ("Plac Miejski", "Miejska") and "wilanow" not in text and "ul miejsk" not in text:
                continue
            if name == "Zabawna" and "zabawn" not in text and re.search(r"\bplac\w* zabaw\b", text):
                if "hasank" not in text:
                    continue
                point = _local_object(gaz, district, "hasanka", source)
            if name == "Aleja Tysiąclecia" and re.search(r"\b(?:pl|plac\w*) tysiaclecia\b", text):
                point = _local_object(gaz, district, "plac tysiaclecia", source)
        if name == "Tężnia solankowa" and district == "Ursus" and "wawer" not in text:
            point = _local_object(gaz, district, "teznia solankowa", source)
        if point and not any((p.get("lat"), p.get("lon")) == (point.get("lat"), point.get("lon")) for p in result):
            result.append(point)
    return result


def _context_mentions(document, mentions, gaz):
    title = normalize(document.get("temat"))
    # Dolina Służewiecka to droga, Dolinka Służewska to park.
    if (re.search(r"\bdolin(?:a|y|ie|e) sluzewieck\w*\b", title)
            and "dolina sluzewiecka" in gaz.streets
            and not any(gaz.match_street(m.get("ulica"), strict=True) == "dolina sluzewiecka"
                        for m in mentions)):
        mentions = [m for m in mentions if normalize(m.get("nazwa")) != "dolinka sluzewska"]
        mentions.append({"rodzaj": "ulica", "ulica": "Dolina Służewiecka"})
    if document.get("dzielnica") == "Ursynów" and "lasku brzozowym" in title and "tezn" in title:
        return [{"rodzaj": "obiekt", "nazwa": "Lasek Brzozowy"}]
    if document.get("dzielnica") != "Ursus":
        return mentions
    if "kladce pkp golabki" in title:
        return [{"rodzaj": "obiekt", "nazwa": "Warszawa Gołąbki"}]
    if "brodatego" in title and "na skraju" in title:
        # Kierunek dojazdu nie oznacza, że inwestycja leży na skrzyżowaniu.
        body = normalize(document.get("tresc"))
        mentions = [m for m in mentions if normalize(m.get("nazwa")) != "na skraju"
                    and not ("od strony ul warszawskiej" in body
                             and normalize(m.get("rodzaj")) == "skrzyzowanie"
                             and "warszawska" in (street_key(m.get("ulica")), street_key(m.get("ulica2"))))]
    if "przystank" in title and len(re.findall(r"\b0\d\b", title)) == 1 and re.search(r" 0\d$", title):
        for item in gaz.objects:
            if (item.get("rodzaj") == "highway=bus_stop" and re.search(r" 0\d$", item["klucz"])
                    and title.endswith(" " + item["klucz"])
                    and gaz.msi_at(item["xy"]) == "Ursus"):
                return [{"rodzaj": "obiekt", "nazwa": item["nazwa"]}]
    return mentions


def locate(document: dict, gaz: Gazetteer, *, use_llm: bool) -> None:
    """Uzupełnia lok_wzmianki (raz) i lokalizacje (za każdym razem)."""
    if document.get("lokalizacja_status") == "reczna":
        document["msi"] = gaz.msi_for_points(document.get("lokalizacje") or [], document.get("obszary_tekst") or ())
        document["obszary"] = document["msi"] or list(document.get("obszary_tekst") or [])
        return
    current = text_hash(document)
    stale = document.get("lok_hash") != current
    # wzmianki ze słownika liczymy co przebieg (tanie, a poprawki słownika działają od razu);
    # gdy jest model, ta sama ścieżka zamienia je na wzmianki z modelu
    from_dictionary = document.get("lok_wzmianki_zrodlo") == "slownik"
    if "lok_wzmianki" not in document or stale or from_dictionary:
        mentions, source = extract_mentions(document, gaz, use_llm=use_llm)
        document["lok_wzmianki"] = mentions
        document["lok_wzmianki_zrodlo"] = source
        document["lok_hash"] = current
    points, problems = [], []
    districts = []
    # wzmianki bez oparcia w treści poza nagłówkiem (np. "Aleje Jerozolimskie" z adresu
    # do korespondencji w każdym piśmie) odrzucamy deterministycznie
    text = (document.get("temat") or "") + "\n" + (document.get("tresc") or "")
    mentions = filter_letterhead_mentions(document, document.get("lok_wzmianki") or [])
    # reguła Wesoła: ulice o nazwach zdublowanych w Wesołej są w Wesołej tylko wtedy,
    # gdy pismo wprost o niej wspomina
    hinted = set(document.get("obszary_tekst") or []) | set(gaz.msi_names_in(text))
    if re.search(r"\bweso", normalize(text)):
        hinted.add("Wesoła")
    exclude_msi = tuple(m for m in AMBIGUOUS_DUPLICATE_MSI if m not in hinted)
    # Korekty dotyczą tylko rozwiązywania. Oryginalną odpowiedź modelu
    # zachowujemy, by można było odtworzyć wynik bez ponownego użycia API.
    mentions = _context_mentions(document, mentions, gaz)
    for mention in mentions:
        kind = normalize(mention.get("rodzaj") or "")
        if kind in ("dzielnica", "obszar"):
            district = gaz.msi_by_name(mention.get("nazwa") or mention.get("ulica") or "")
            if district and district not in districts:
                districts.append(district)
        point, problem = resolve_mention(mention, gaz, document.get("lok_wzmianki_zrodlo", "?"),
                                         exclude_msi=exclude_msi, district=document.get("dzielnica"))
        if problem:
            problems.append(problem)
        if point is None:
            continue
        # Sąsiednie słupki tego samego przystanku mogą leżeć kilkanaście
        # metrów od siebie. Numer jest tu częścią nazwy obiektu.
        duplicate = any(
            abs(p["lat"] - point["lat"]) < 0.0002 and abs(p["lon"] - point["lon"]) < 0.0003
            and not (p["precyzja"] == point["precyzja"] == "obiekt"
                     and p["nazwa"] != point["nazwa"]
                     and re.search(r" 0\d$", p["nazwa"]) and re.search(r" 0\d$", point["nazwa"]))
            for p in points)
        if not duplicate:
            points.append(point)
    # obszar (osiedle) tylko wtedy, gdy nie ma nic dokładniejszego
    points = verified_points(document, points, gaz)
    precise = [p for p in points if p["precyzja"] != "obszar"]
    document["lokalizacje"] = precise or points
    document["lokalizacja_problemy"] = problems
    document["dzielnice_tekst"] = districts
    if document["lokalizacje"]:
        document["lokalizacja_status"] = "ok"
    elif mentions and not districts:
        document["lokalizacja_status"] = "nierozpoznane"
    else:
        document["lokalizacja_status"] = "brak"
    document["lok_gazetteer"] = gaz.version
    document["msi"] = gaz.msi_for_points(document["lokalizacje"], districts, exclude_msi=exclude_msi)
    # dzielnica do filtrów: z położenia punktów oraz dzielnice wskazane w piśmie wprost
    document["obszary"] = _merge_names(document["msi"], districts)


def _merge_names(first: list, second: list) -> list:
    merged = list(first or [])
    merged.extend(name for name in second or [] if name not in merged)
    order = {name: index for index, name in enumerate(config.MSI_ORDER)}
    return sorted(merged, key=lambda name: order.get(name, 99))
