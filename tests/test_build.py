"""Test budowania strony: chip dzielnicy "Ogólne" w szablonie mapy."""
import json

import pipeline.config as config
from pipeline import build


def _doc(id_: str, msi=None):
    return {
        "id": id_,
        "typ": "interpelacja",
        "numer": id_.split("-")[-1],
        "data": "2026-12-01",
        "temat": "Temat " + id_,
        "radni": ["Testowy Radny"],
        "kluby": ["PiS"],
        "kategorie": ["inne"],
        "obszary": [],
        "dzielnice": msi or [],
        "status": "odpowiedziano",
        "url_bip": "https://example.pl/" + id_,
        "pts": [],
        "msi": msi or [],
    }


def test_build_site_zawiera_chip_ogolne(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "SITE_DIR", tmp_path)
    monkeypatch.setattr(config, "MAP_DIR", tmp_path)
    docs = [_doc("interpelacja-1", ["Ursynów"]), _doc("interpelacja-2", [])]
    build.build_site(docs, None, None)
    html = (tmp_path / "index.html").read_text(encoding="utf-8")
    assert 'data-value="Ogólne"' in html
    assert 'data-count-msi="Ogólne"' in html
    # dane do JS: pismo bez dzielnicy nadal w dokumentach
    dane = json.loads((tmp_path / "dane.json").read_text(encoding="utf-8"))
    assert len(dane["dokumenty"]) == 2
    # krótkie etykiety klubów (Klub PiS, Klub KO, Klub MJN-Lewica) w danych do wykresu radnych
    assert dane["kluby"]["PiS"].get("skrot") == "PiS"
    assert dane["kluby"]["inne"].get("skrot") == "Niezrzeszeni"
