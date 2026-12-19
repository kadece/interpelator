"""Budowa strony statycznej w docs/: mapa interpelacji Rady m.st. Warszawy (strona główna)."""
import json

from jinja2 import Environment, FileSystemLoader

from . import config, kluby, typografia


def _env() -> Environment:
    return Environment(
        loader=FileSystemLoader(str(config.TEMPLATES_DIR)),
        autoescape=True,
        trim_blocks=True,
        lstrip_blocks=True,
    )


def map_record(d: dict) -> dict:
    points = [[p["lat"], p["lon"], p.get("precyzja", ""), p.get("nazwa", "")]
              for p in d.get("lokalizacje") or [] if p.get("lat") is not None]
    record = {
        "id": d["id"],
        "typ": d.get("typ"),
        "nr": d.get("numer"),
        "data": kluby.iso_date(d.get("data")),
        "radni": d.get("radni") or kluby.split_names(d.get("radny") or ""),
        "kluby": d.get("kluby") or ["inne"],
        "temat": d.get("temat"),
        "pyt": d.get("podsumowanie_pismo"),
        "odp": d.get("podsumowanie_odpowiedz") or None,
        "status": d.get("status"),
        "url": d.get("url_bip"),
        "msi": d.get("obszary") or None,
        "tem": [t for t in d.get("tematy") or [] if t != "inne"] or None,
        "pts": points,
    }
    return {key: value for key, value in record.items() if value not in (None, [], "")} | {"pts": points}


def _simplify(ring: list, tolerance: float = 0.00012) -> list:
    """Uproszczenie obrysu (Douglas-Peucker, stopnie): granice dzielnic z OSM mają tysiące punktów."""
    if len(ring) < 5:
        return ring

    def dp(points):
        (x1, y1), (x2, y2) = points[0], points[-1]
        dx, dy = x2 - x1, y2 - y1
        norm = (dx * dx + dy * dy) ** 0.5 or 1e-12
        index, worst = 0, 0.0
        for i in range(1, len(points) - 1):
            x, y = points[i]
            distance = abs(dy * x - dx * y + x2 * y1 - y2 * x1) / norm
            if distance > worst:
                index, worst = i, distance
        if worst <= tolerance:
            return [points[0], points[-1]]
        return dp(points[:index + 1])[:-1] + dp(points[index:])

    middle = len(ring) // 2  # pierścień zamknięty: dzielimy na dwie połowy
    simplified = dp(ring[:middle + 1])[:-1] + dp(ring[middle:])
    return [[round(x, 5), round(y, 5)] for x, y in simplified]


def boundary_geojson(gaz_data) -> dict:
    if not gaz_data or not gaz_data.get("granica"):
        return {"type": "FeatureCollection", "features": []}
    rings = [_simplify(ring) for ring in gaz_data["granica"]]
    return {"type": "FeatureCollection", "features": [{
        "type": "Feature",
        "properties": {"nazwa": "m.st. Warszawa"},
        "geometry": {"type": "Polygon" if len(rings) == 1 else "MultiPolygon",
                     "coordinates": rings if len(rings) == 1 else [[ring] for ring in rings]},
    }]}


def msi_geojson(gaz_data) -> dict:
    features = []
    for name, rings in ((gaz_data or {}).get("msi") or {}).items():
        features.append({"type": "Feature", "properties": {"nazwa": name},
                         "geometry": {"type": "Polygon", "coordinates": [_simplify(r) for r in rings]}})
    return {"type": "FeatureCollection", "features": features}


def district_geojson(gaz_data, nazwa: str) -> dict:
    """Granica jednej dzielnicy (nazwa jak w config/dzielnice.yml) do mapy na jej stronie.

    Pusta FeatureCollection, gdy gazetteer nie ma danych (strona dziala wtedy bez granicy).
    """
    rings = ((gaz_data or {}).get("msi") or {}).get(nazwa)
    if not rings:
        return {"type": "FeatureCollection", "features": []}
    simplified = [_simplify(ring) for ring in rings]
    return {"type": "FeatureCollection", "features": [{
        "type": "Feature",
        "properties": {"nazwa": nazwa},
        "geometry": {"type": "Polygon" if len(simplified) == 1 else "MultiPolygon",
                     "coordinates": simplified if len(simplified) == 1
                     else [[ring] for ring in simplified]},
    }]}


def map_filters(documents: list) -> dict:
    """Wartości filtrów dzielnic i kategorii (w ustalonej kolejności)."""
    from . import classify  # lokalnie: unikamy importu modelu przy samym budowaniu
    try:
        topics = [t for t in (classify.load_taxonomy().get("tematy") or {}) if t != "inne"]
    except OSError:
        topics = []
    used = {t for d in documents for t in d.get("tematy") or []}
    topics = [t for t in topics if t in used] + sorted(used - set(topics) - {"inne"})
    return {"msi": list(config.MSI_ORDER), "kategorie": topics}


def _version(payload: dict) -> str:
    """Skrót danych i plików strony: zmienia się przy każdej zmianie, więc omija pamięć podręczną."""
    import hashlib
    digest = hashlib.sha1(json.dumps(payload, ensure_ascii=False, sort_keys=True).encode("utf-8"))
    for name in ("mapa.js", "mapa.css"):
        digest.update((config.STATIC_DIR / name).read_bytes())
    return digest.hexdigest()[:10]


def build_map(documents: list, clubs_cfg: dict, gaz_data, env: Environment) -> None:
    config.MAP_DIR.mkdir(parents=True, exist_ok=True)
    dates = sorted(kluby.iso_date(d.get("data")) for d in documents if kluby.iso_date(d.get("data")))
    used_clubs = {code for d in documents for code in d.get("kluby") or ["inne"]}
    payload = {
        "kluby": kluby.club_meta(clubs_cfg),
        # tylko kluby, które mają pisma (kluby Lewicy zmieniały się w trakcie kadencji)
        "kolejnosc": [code for code in (clubs_cfg.get("kluby") or {}) if code in used_clubs]
                     + (["inne"] if "inne" in used_clubs else []),
        "stan": max((d.get("updated") or d.get("created") or "") for d in documents) if documents else None,
        "od": dates[0] if dates else None,
        "urzad": list(config.URZAD_LATLON),
        "dokumenty": [map_record(d) for d in documents],
    }
    filters = map_filters(documents)
    with open(config.MAP_DIR / "dane.json", "w", encoding="utf-8") as handle:
        json.dump(payload, handle, ensure_ascii=False, separators=(",", ":"))
    with open(config.MAP_DIR / "granica.geojson", "w", encoding="utf-8") as handle:
        json.dump(boundary_geojson(gaz_data), handle, ensure_ascii=False, separators=(",", ":"))
    with open(config.MAP_DIR / "msi.geojson", "w", encoding="utf-8") as handle:
        json.dump(msi_geojson(gaz_data), handle, ensure_ascii=False, separators=(",", ":"))
    site = config.load_site()
    (config.MAP_DIR / "index.html").write_text(
        typografia.html(env.get_template("mapa.html").render(
            kluby=payload["kluby"], kolejnosc=payload["kolejnosc"],
            msi=filters["msi"], kategorie=filters["kategorie"],
            od=payload["od"], strona=(site.get("adres") or "").rstrip("/"),
            wersja=_version(payload))),
        encoding="utf-8",
    )
    for name in ("mapa.js", "mapa.css", "favicon.svg", "syrenka.png", "logo.png", "interpelator-og.png"):
        source = config.STATIC_DIR / name
        if source.exists():
            (config.MAP_DIR / name).write_bytes(source.read_bytes())


def build_site(documents: list, clubs_cfg: dict = None, gaz_data=None) -> None:
    clubs_cfg = clubs_cfg if clubs_cfg is not None else kluby.load_clubs()
    env = _env()
    config.SITE_DIR.mkdir(parents=True, exist_ok=True)
    (config.SITE_DIR / ".nojekyll").write_text("", encoding="utf-8")
    (config.SITE_DIR / "robots.txt").write_text("User-agent: *\nAllow: /\n", encoding="utf-8")
    # własna domena (GitHub Pages czyta docs/CNAME); pusta wartość = adres github.io
    domain = (config.load_site().get("domena") or "").strip()
    cname = config.SITE_DIR / "CNAME"
    if domain:
        cname.write_text(domain + "\n", encoding="utf-8")
    elif cname.exists():
        cname.unlink()
    build_map(documents, clubs_cfg, gaz_data, env)
    from . import dzielnice  # lokalnie: strony rad dzielnic (osobny moduł i dane)
    dzielnice.build(env, gaz_data)
