"""Słownik geograficzny Warszawy z OpenStreetMap (Overpass): granica, dzielnice, ulice, adresy, obiekty, osiedla.

Wynik trafia do data/geo/gazetteer.json.gz (commitowany - mapa i lokalizacja działają
bez sieci). Odświeżanie: ``python -m pipeline.run --refresh-geo`` albo automatycznie,
gdy pliku nie ma lub jest starszy niż GAZETTEER_MAX_AGE_DAYS.

Dane dla całego miasta są duże, więc pobieramy je kilkoma zapytaniami (granice, ulice,
adresy, obiekty) i zapisujemy tylko potrzebne pola.

W danych pole "msi" zawiera dzielnice (admin_level=9) - nazwa zachowana z wersji dla
Ursusa, gdzie były to obszary MSI. Obszary MSI Warszawy (admin_level=10, np. Gocław,
Tarchomin) trafiają do "osiedla" jako punkty orientacyjne.
"""
import datetime as dt
import gzip
import json
import time

import requests

from . import config

GAZETTEER_PATH = config.GEO_DIR / "gazetteer.json.gz"
GAZETTEER_MAX_AGE_DAYS = 180

# m.st. Warszawa: relacja 336075 (admin_level=6) -> obszar Overpass 3600336075
_AREA = "area(3600336075)->.w;"
_HEAD = "[out:json][timeout:300][maxsize:536870912];"
# prostokąt otaczający Warszawę (S, W, N, E) dzielony na kafelki: małe zapytania przechodzą
# przez przeciążone serwery Overpass, a pobrane kafelki zapisujemy (wznowienie po błędzie)
_BBOX = (52.09, 20.85, 52.37, 21.28)
_TILES = 4

_OBJECT_FILTERS = [
    '["name"]["amenity"~"^(school|kindergarten|library|community_centre|arts_centre|townhall|clinic|hospital|doctors|post_office|fire_station|police|place_of_worship|university|college|theatre|cinema|marketplace|social_facility|nursing_home|childcare|bus_station|parking|public_bath|swimming_pool|courthouse|prison|music_school|ferry_terminal|grave_yard)$"]',
    '["name"]["leisure"~"^(park|garden|sports_centre|stadium|pitch|playground|nature_reserve|swimming_pool|dog_park|fitness_station|ice_rink|track|recreation_ground|water_park|common)$"]',
    '["name"]["landuse"~"^(cemetery|recreation_ground|allotments)$"]',
    '["name"]["natural"~"^(wood|water|wetland)$"]',
    '["name"]["railway"~"^(station|halt|tram_stop)$"]',
    '["name"]["highway"="bus_stop"]',
    '["name"]["tourism"~"^(museum|zoo|attraction)$"]',
    '["name"]["bridge"="yes"]["highway"]',
    '["name"]["man_made"="bridge"]',
]

# (nazwa części, zapytanie z {bbox} albo bez, czy dzielić na kafelki)
_PARTS = [
    ("granica", _HEAD + "rel(336075);\nout geom;\n", False),
    ("dzielnice", _HEAD + _AREA + 'rel(area.w)["boundary"="administrative"]["admin_level"="9"];\nout geom;\n', False),
    ("msi", _HEAD + _AREA + 'rel(area.w)["boundary"="administrative"]["admin_level"="10"];\nout center tags;\n', False),
    ("osiedla", _HEAD + _AREA + 'node(area.w)["place"~"^(suburb|quarter|neighbourhood|locality|village|hamlet)$"];\nout tags;\n', False),
    # kafelki: sam prostokąt (bez filtra obszaru - tańszy dla serwera); przycięcie do granicy
    # miasta robi build_from_overpass
    ("ulice", _HEAD + 'way({bbox})["highway"]["name"]'
              '["highway"!~"^(bus_stop|platform|elevator|proposed|construction|corridor)$"];\nout geom tags;\n', True),
    ("adresy", _HEAD + 'nwr({bbox})["addr:housenumber"]["addr:street"];\nout center tags;\n', True),
    ("obiekty", _HEAD + "".join('nwr({bbox})%s;\nout center tags;\n' % f for f in _OBJECT_FILTERS), True),
]
_PARTS_DIR = config.GEO_DIR / "czesci"


def _tiles():
    south, west, north, east = _BBOX
    dy, dx = (north - south) / _TILES, (east - west) / _TILES
    for row in range(_TILES):
        for col in range(_TILES):
            yield "%.4f,%.4f,%.4f,%.4f" % (south + row * dy, west + col * dx,
                                           south + (row + 1) * dy, west + (col + 1) * dx)


def _overpass(query: str) -> dict:
    last = None
    for attempt in range(4):
        for url in config.OVERPASS_MIRRORS:
            try:
                response = requests.post(url, data={"data": query}, timeout=(20, 400),
                                         headers={"User-Agent": "interpelacje-warszawa/1.0"})
                if response.status_code == 200:
                    payload = response.json()
                    if "runtime error" in str(payload.get("remark", "")):
                        raise ValueError(payload["remark"][:200])
                    return payload
                last = "%s HTTP %d" % (url, response.status_code)
            except (requests.RequestException, ValueError) as error:
                last = "%s: %s" % (url, str(error)[:200])
            print("  ! Overpass: %s" % last, flush=True)
        time.sleep(30 * (attempt + 1))
    raise RuntimeError("Overpass nie odpowiada: %s" % last)


def _fetch_parts() -> list:
    """Wszystkie elementy z części i kafelków; gotowe części czytane z dysku (wznowienie)."""
    _PARTS_DIR.mkdir(parents=True, exist_ok=True)
    elements, seen = [], set()
    for name, query, tiled in _PARTS:
        boxes = list(_tiles()) if tiled else [None]
        for index, box in enumerate(boxes):
            path = _PARTS_DIR / ("%s-%02d.json" % (name, index))
            if path.exists():
                part = json.loads(path.read_text(encoding="utf-8"))
            else:
                print("Overpass: %s %s" % (name, "(%d/%d)" % (index + 1, len(boxes)) if box else ""), flush=True)
                part = _overpass(query.replace("{bbox}", box or "")).get("elements", [])
                path.write_text(json.dumps(part, ensure_ascii=False), encoding="utf-8")
                time.sleep(3)
            for element in part:
                key = (element.get("type"), element.get("id"))
                if key in seen:
                    continue  # element na styku kafelków
                seen.add(key)
                elements.append(element)
    return elements

def _stitch_rings(ways: list) -> list:
    """Skleja odcinki (listy [lon, lat]) w zamknięte pierścienie."""
    pending = [list(way) for way in ways if len(way) >= 2]
    rings = []
    while pending:
        ring = pending.pop(0)
        changed = True
        while changed and ring[0] != ring[-1]:
            changed = False
            for index, way in enumerate(pending):
                if way[0] == ring[-1]:
                    ring += way[1:]
                elif way[-1] == ring[-1]:
                    ring += list(reversed(way))[1:]
                elif way[-1] == ring[0]:
                    ring = way[:-1] + ring
                elif way[0] == ring[0]:
                    ring = list(reversed(way))[:-1] + ring
                else:
                    continue
                pending.pop(index)
                changed = True
                break
        if len(ring) >= 4:
            if ring[0] != ring[-1]:
                ring.append(ring[0])
            rings.append(ring)
    return rings


def _outer_ways(element: dict) -> list:
    return [[[round(p["lon"], 6), round(p["lat"], 6)] for p in member["geometry"]]
            for member in element.get("members", [])
            if member.get("type") == "way" and member.get("role") in ("outer", "") and member.get("geometry")]


def msi_from_ways(msi_ways: dict) -> dict:
    """{nazwa: [odcinki]} -> {nazwa: [pierścienie]} (pomija obszary, których nie da się zamknąć)."""
    result = {}
    for name, ways in sorted(msi_ways.items()):
        rings = _stitch_rings(ways)
        if rings:
            result[name] = rings
    return result


def _center(element: dict):
    if "lat" in element and "lon" in element:
        return element["lat"], element["lon"]
    center = element.get("center")
    if center:
        return center["lat"], center["lon"]
    return None


def _object_kind(tags: dict) -> str:
    for key in ("amenity", "leisure", "landuse", "railway", "tourism", "natural", "man_made", "highway"):
        if tags.get(key):
            return "%s=%s" % (key, tags[key])
    return "inne"


def _point_in_rings(lon: float, lat: float, rings: list) -> bool:
    inside = False
    for ring in rings:
        for index in range(len(ring) - 1):
            (x1, y1), (x2, y2) = ring[index], ring[index + 1]
            if (y1 > lat) != (y2 > lat) and x1 + (lat - y1) * (x2 - x1) / (y2 - y1) > lon:
                inside = not inside
    return inside


def _boundary_rings(elements: list) -> list:
    ways = []
    for element in elements:
        tags = element.get("tags", {})
        if (element.get("type") == "relation" and tags.get("boundary") == "administrative"
                and tags.get("admin_level") not in ("9", "10")):
            ways.extend(_outer_ways(element))
    return _stitch_rings(ways)


def build_from_overpass(payload: dict) -> dict:
    elements = payload.get("elements", [])
    rings = _boundary_rings(elements)
    if not rings:
        raise RuntimeError("Nie udało się złożyć granicy Warszawy z danych OSM")
    xs = [p[0] for ring in rings for p in ring]
    ys = [p[1] for ring in rings for p in ring]
    box = (min(xs), min(ys), max(xs), max(ys))

    def inside(lon, lat):
        # kafelki to prostokąty: obiekty spoza miasta (Ząbki, Piaseczno...) odrzucamy tutaj
        return box[0] <= lon <= box[2] and box[1] <= lat <= box[3] and _point_in_rings(lon, lat, rings)

    boundary_ways, streets, addresses, objects, areas = [], {}, [], [], []
    msi_ways = {}
    seen_objects = set()
    seen_addresses = set()
    for element in elements:
        tags = element.get("tags", {})
        kind = element.get("type")
        if kind == "relation" and tags.get("boundary") == "administrative":
            level = tags.get("admin_level")
            if level == "9":
                msi_ways.setdefault(tags.get("name", "?"), []).extend(_outer_ways(element))
            elif level == "10":
                # obszar MSI (Gocław, Tarchomin...) - punkt orientacyjny do wzmianek "obszar"
                position = _center(element)
                if position and tags.get("name"):
                    areas.append({"nazwa": tags["name"], "lat": round(position[0], 6),
                                  "lon": round(position[1], 6), "msi": True})
            else:
                boundary_ways.extend(_outer_ways(element))
            continue
        # ulice mają geometrię (out geom); mosty z zapytania o obiekty mają tylko środek (out center)
        if kind == "way" and tags.get("highway") and tags.get("name") and element.get("geometry"):
            line = [[round(p["lon"], 6), round(p["lat"], 6)] for p in element["geometry"]]
            if any(inside(x, y) for x, y in line[::max(1, len(line) // 8)] + [line[-1]]):
                streets.setdefault(tags["name"], []).append(line)
            continue
        position = _center(element)
        if position is None:
            continue
        lat, lon = round(position[0], 6), round(position[1], 6)
        if not inside(lon, lat):
            continue
        if tags.get("addr:housenumber") and tags.get("addr:street"):
            key = (tags["addr:street"], tags["addr:housenumber"])
            if key not in seen_addresses:
                seen_addresses.add(key)
                addresses.append([tags["addr:street"], tags["addr:housenumber"], lat, lon])
        if tags.get("place") and tags.get("name"):
            areas.append({"nazwa": tags["name"], "lat": lat, "lon": lon})
            continue
        if tags.get("name") and (tags.get("amenity") or tags.get("leisure") or tags.get("landuse")
                                 or tags.get("railway") or tags.get("highway") or tags.get("tourism")
                                 or tags.get("natural") or tags.get("man_made")):
            key = (tags["name"], round(lat, 4), round(lon, 4))
            if key in seen_objects:
                continue
            seen_objects.add(key)
            item = {"nazwa": tags["name"], "rodzaj": _object_kind(tags), "lat": lat, "lon": lon}
            if tags.get("addr:street"):
                item["ulica"] = tags["addr:street"]
                item["numer"] = tags.get("addr:housenumber")
            objects.append(item)
    unique_areas = {}
    for area in areas:
        # obszar MSI ma pierwszeństwo przed punktem place=* o tej samej nazwie
        if area["nazwa"] not in unique_areas or area.get("msi"):
            unique_areas[area["nazwa"]] = area
    return {
        "wersja": dt.date.today().isoformat(),
        "zrodlo": "© autorzy OpenStreetMap (ODbL)",
        "granica": rings,
        "msi": msi_from_ways(msi_ways),
        "ulice": streets,
        "adresy": addresses,
        "obiekty": objects,
        "osiedla": list(unique_areas.values()),
    }


def refresh() -> dict:
    gazetteer = build_from_overpass({"elements": _fetch_parts()})
    save(gazetteer)
    for path in _PARTS_DIR.glob("*.json"):   # komplet zapisany - części niepotrzebne
        path.unlink()
    print("Gazetteer: %d ulic, %d adresow, %d obiektow, %d osiedli, dzielnice: %d (%s)" % (
        len(gazetteer["ulice"]), len(gazetteer["adresy"]), len(gazetteer["obiekty"]), len(gazetteer["osiedla"]),
        len(gazetteer["msi"]), ", ".join(gazetteer["msi"]) or "brak"))
    return gazetteer


def save(gazetteer: dict) -> None:
    config.GEO_DIR.mkdir(parents=True, exist_ok=True)
    raw = json.dumps(gazetteer, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    # mtime=0: ten sam słownik = te same bajty (git nie widzi zmiany bez zmiany danych)
    with open(GAZETTEER_PATH, "wb") as handle:
        with gzip.GzipFile(fileobj=handle, mode="wb", mtime=0) as packed:
            packed.write(raw)


def _read() -> dict:
    with gzip.open(GAZETTEER_PATH, "rt", encoding="utf-8") as handle:
        data = json.load(handle)
    # adresy zapisane zwięźle jako [ulica, numer, lat, lon]
    data["adresy"] = [a if isinstance(a, dict) else {"ulica": a[0], "numer": a[1], "lat": a[2], "lon": a[3]}
                      for a in data.get("adresy") or []]
    return data


def load(*, refresh_if_stale: bool = False):
    if GAZETTEER_PATH.exists():
        gazetteer = _read()
        if not refresh_if_stale:
            return gazetteer
        try:
            age = (dt.date.today() - dt.date.fromisoformat(gazetteer.get("wersja", "1970-01-01"))).days
        except ValueError:
            age = 10 ** 6
        if age <= GAZETTEER_MAX_AGE_DAYS and gazetteer.get("msi"):
            return gazetteer
        try:
            refresh()
            return _read()
        except RuntimeError as error:
            print("  ! Odswiezenie gazetteera nie powiodlo sie (%s); uzywam starego" % error)
            return gazetteer
    if refresh_if_stale:
        try:
            refresh()
            return _read()
        except RuntimeError as error:
            print("  ! Nie udalo sie pobrac gazetteera z OSM (%s); lokalizacja pominieta" % error)
    return None
