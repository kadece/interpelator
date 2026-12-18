"""Testy mapy na stronach dzielnic: district_geojson i zapis granica.geojson w build()."""
import json

from pipeline import build, config, dzielnice

# sztuczny pierscien (lon, lat) jak w gazetteerze: okolica Rembertowa
RING = [[21.10, 52.26], [21.16, 52.26], [21.16, 52.30], [21.10, 52.30], [21.10, 52.26]]
RING2 = [[21.20, 52.26], [21.26, 52.26], [21.26, 52.30], [21.20, 52.30], [21.20, 52.26]]


def test_district_geojson_pusta_kolekcja_bez_danych():
    pusta = {"type": "FeatureCollection", "features": []}
    assert build.district_geojson(None, "Rembertów") == pusta
    assert build.district_geojson({}, "Rembertów") == pusta
    assert build.district_geojson({"msi": {}}, "Rembertów") == pusta
    assert build.district_geojson({"msi": None}, "Rembertów") == pusta
    # znana dzielnica, ale nie ma jej w gazetteerze
    assert build.district_geojson({"msi": {"Bemowo": [RING]}}, "Rembertów") == pusta


def test_district_geojson_polygon_dla_jednego_pierscienia():
    fc = build.district_geojson({"msi": {"Rembertów": [RING]}}, "Rembertów")
    assert fc["type"] == "FeatureCollection"
    assert len(fc["features"]) == 1
    feature = fc["features"][0]
    assert feature["type"] == "Feature"
    assert feature["properties"]["nazwa"] == "Rembertów"
    assert feature["geometry"]["type"] == "Polygon"
    assert len(feature["geometry"]["coordinates"]) == 1  # jeden pierscien
    ring = feature["geometry"]["coordinates"][0]
    assert ring[0] == RING[0] and ring[-1] == RING[-1]  # kolejnosc [lon, lat] zachowana


def test_district_geojson_multipolygon_dla_dwoch_pierscieni():
    fc = build.district_geojson({"msi": {"Rembertów": [RING, RING2]}}, "Rembertów")
    geometry = fc["features"][0]["geometry"]
    assert geometry["type"] == "MultiPolygon"
    assert len(geometry["coordinates"]) == 2
    assert all(len(polygon) == 1 for polygon in geometry["coordinates"])  # po jednym pierscieniu
    assert fc["features"][0]["properties"]["nazwa"] == "Rembertów"


def _doc():
    return {
        "slug": "jan-kowalski-interpelacja-nr-1",
        "typ": "interpelacja", "numer": 1, "data": "2026-12-01",
        "temat": "Remont chodnika", "radny": "Kowalski Jan", "klub": "Klub Radnych KO",
        "status": "udzielono",
        "lokalizacje": [{"lat": 52.27, "lon": 21.15}],
    }


def _build(tmp_path, monkeypatch, gaz_data):
    """Build tylko dla Rembertowa (pozostale dzielnice bez danych sa pomijane)."""
    monkeypatch.setattr(config, "SITE_DIR", tmp_path / "docs")
    monkeypatch.setattr(dzielnice, "DATA_DIR", tmp_path / "data")
    (tmp_path / "docs").mkdir()  # w realnym przeplywie katalog tworzy build.build_site
    dzielnice.save_documents("rembertow", [_doc()])
    dzielnice.build(build._env(), gaz_data)
    return tmp_path / "docs" / "dzielnice" / "rembertow"


def test_build_bez_gaz_data_nie_tworzy_granicy(tmp_path, monkeypatch):
    out = _build(tmp_path, monkeypatch, None)
    assert not (out / "granica.geojson").exists()
    assert (out / "dane.json").exists()  # strona i dane powstaja jak dotychczas
    assert (out / "index.html").exists()


def test_build_z_gaz_data_zapisuje_granice(tmp_path, monkeypatch):
    out = _build(tmp_path, monkeypatch, {"msi": {"Rembertów": [RING]}})
    path = out / "granica.geojson"
    assert path.exists()
    granica = json.loads(path.read_text(encoding="utf-8"))
    assert granica["type"] == "FeatureCollection"
    assert len(granica["features"]) == 1
    feature = granica["features"][0]
    assert feature["properties"]["nazwa"] == "Rembertów"
    assert feature["geometry"]["type"] == "Polygon"
    # strona ma kontener mapy i Leaflet z CDN
    html = (out / "index.html").read_text(encoding="utf-8")
    assert 'id="dz-map"' in html
    assert "leaflet" in html
    assert "dzielnica-mapa.js" in html


def test_build_z_gaz_data_bez_dzielnicy_nie_tworzy_granicy(tmp_path, monkeypatch):
    # gazetteer nie zna dzielnicy -> brak pliku, ale build przechodzi
    out = _build(tmp_path, monkeypatch, {"msi": {"Bemowo": [RING]}})
    assert not (out / "granica.geojson").exists()
    assert (out / "dane.json").exists()
