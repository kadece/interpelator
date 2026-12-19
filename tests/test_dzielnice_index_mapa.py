"""Testy nowego widoku mapy na indexie dzielnic (dzielnice.html): szablon, build, cache-buster."""
import json
import re

from pipeline import build, config, dzielnice


def test_szablon_indexu_ma_sekcje_mapy_i_zachowuje_karty():
    html = (config.REPO_ROOT / "templates" / "dzielnice.html").read_text(encoding="utf-8")
    # nowa sekcja mapy: guziki, kontener mapy, panel listy z licznikiem i linkiem
    for element_id in ("dz-index-buttons", "dz-index-map", "dz-index-map-wrap",
                       "dz-index-list", "dz-index-count", "dz-index-full"):
        assert 'id="%s"' % element_id in html, element_id
    assert "window.DZIELNICE" in html and "dzielnice|tojson" in html  # dane do guzikow
    assert "dzielnice-mapa.js" in html                                # nowy modul
    assert "leaflet" in html.lower()                                  # Leaflet z CDN (css + js)
    # dotychczasowa siatka kart bez zmian (linki do pelnych stron dzielnic)
    assert 'class="dz-grid"' in html
    assert 'class="dz-card" href="dzielnice/{{ d.slug }}/"' in html
    assert 'class="dz-name"' in html
    assert 'class="dz-count"' in html


def _doc():
    return {
        "slug": "jan-kowalski-interpelacja-nr-1",
        "typ": "interpelacja", "numer": 1, "data": "2026-12-01",
        "temat": "Remont chodnika", "radny": "Kowalski Jan", "klub": "Klub Radnych KO",
        "status": "udzielono",
        "lokalizacje": [{"lat": 52.27, "lon": 21.15}],
    }


def _build_index(tmp_path, monkeypatch):
    """Build indexu z danymi tylko dla Bemowa (pozostale dzielnice z count=0)."""
    monkeypatch.setattr(config, "SITE_DIR", tmp_path / "docs")
    monkeypatch.setattr(dzielnice, "DATA_DIR", tmp_path / "data")
    (tmp_path / "docs").mkdir()  # w realnym przeplywie katalog tworzy build.build_site
    dzielnice.save_documents("bemowo", [_doc()])
    dzielnice.build(build._env(), None)
    return tmp_path / "docs"


def test_build_indexu_wstrzykuje_dzielnice_i_kopiuje_modul(tmp_path, monkeypatch):
    docs_dir = _build_index(tmp_path, monkeypatch)
    html = (docs_dir / "dzielnice.html").read_text(encoding="utf-8")
    assert 'id="dz-index-map"' in html
    assert 'id="dz-index-buttons"' in html
    assert "dzielnice-mapa.js" in html
    assert "leaflet" in html.lower()

    # window.DZIELNICE: 18 wpisow {slug, nazwa, count} w kolejnosci z config/dzielnice.yml
    match = re.search(r"window\.DZIELNICE = (\[.*?\]);</script>", html, re.S)
    assert match, "brak window.DZIELNICE w zbudowanym indexie"
    data = json.loads(match.group(1))
    assert [d["slug"] for d in data] == [d["slug"] for d in dzielnice.load_dzielnice()]
    assert len(data) == 18
    assert data[0] == {"slug": "bemowo", "nazwa": "Bemowo", "count": 1}  # jedyne dane w fixture
    assert all(set(d) == {"slug", "nazwa", "count"} for d in data)
    assert sum(d["count"] for d in data) == 1

    # dotychczasowa siatka 18 kart zachowana
    assert html.count('class="dz-card"') == 18
    assert html.count('class="dz-name"') == 18
    assert html.count('class="dz-count"') == 18
    assert 'href="dzielnice/bemowo/"' in html

    # nowy modul skopiowany do docs (identyczny ze static) obok pozostalych statykow
    for name in ("dzielnice-mapa.js", "dzielnice.js", "dzielnica-mapa.js", "mapa.css"):
        copied = docs_dir / name
        assert copied.exists(), name
        assert copied.read_bytes() == (config.STATIC_DIR / name).read_bytes(), name


def test_version_reaguje_na_nowy_modul(tmp_path, monkeypatch):
    """_version() hashuje dzielnice-mapa.js — zmiana modulu zmienia cache-buster ?v=."""
    static = tmp_path / "static"
    static.mkdir()
    for name in ("dzielnice.js", "dzielnica-mapa.js", "dzielnice-mapa.js", "mapa.css"):
        (static / name).write_bytes(b"v1-" + name.encode("ascii"))
    monkeypatch.setattr(config, "STATIC_DIR", static)
    monkeypatch.setattr(dzielnice, "DATA_DIR", tmp_path / "data")  # bez danych dzielnic
    v1 = dzielnice._version()
    (static / "dzielnice-mapa.js").write_bytes(b"v2-zmiana-modulu")
    assert dzielnice._version() != v1
    (static / "dzielnice-mapa.js").write_bytes(b"v1-dzielnice-mapa.js")
    assert dzielnice._version() == v1  # powrot do tresci = powrot hasha
