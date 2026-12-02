import pytest

from pipeline import geo

# Sztuczny "Ursus": kwadrat lon 20.86-20.92, lat 52.18-52.21.
FAKE = {
    "wersja": "2026-01-01",
    "granica": [[[20.86, 52.18], [20.92, 52.18], [20.92, 52.21], [20.86, 52.21], [20.86, 52.18]]],
    "ulice": {
        # dwa kawałki w odwrotnej kolejności
        "Henryka Brodatego": [[[20.885, 52.19], [20.90, 52.19]], [[20.87, 52.19], [20.885, 52.19]]],
        "Regulska": [[[20.88, 52.18], [20.88, 52.20]]],
        # biegnie tuż za północną granicą i daleko poza Ursus na zachód i wschód
        "Połczyńska": [[[20.70, 52.2115], [20.80, 52.2115], [20.95, 52.2115], [21.0, 52.2115]]],
        "Feliksa Gierdziejewskiego": [[[20.905, 52.214], [20.905, 52.205]]],
        # ulica spoza Ursusa (np. złapana przy pobieraniu bboxem)
        "Ryżowa": [[[20.88, 52.25], [20.89, 52.25]]],
        "Posag 7 Panien": [[[20.90, 52.185], [20.91, 52.185]]],
        "Plac Czerwca 1976 r.": [[[20.875, 52.195], [20.876, 52.195]]],
    },
    "adresy": [
        {"ulica": "Henryka Brodatego", "numer": "55", "lat": 52.1901, "lon": 20.893},
        {"ulica": "Regulska", "numer": "10", "lat": 52.185, "lon": 20.8801},
        {"ulica": "Regulska", "numer": "14", "lat": 52.186, "lon": 20.8801},
        {"ulica": "Plac Czerwca 1976 r.", "numer": "1", "lat": 52.1951, "lon": 20.8755},
    ],
    "obiekty": [
        {"nazwa": "Szkoła Podstawowa nr 2 im. Jana Kowalskiego", "rodzaj": "amenity=school",
         "lat": 52.20, "lon": 20.87, "ulica": None, "numer": None},
    ],
    "osiedla": [{"nazwa": "Gołąbki", "lat": 52.205, "lon": 20.87}],
    # dwa sztuczne obszary MSI: zachodni i wschodni (granica na lon 20.89)
    "msi": {
        "Gołąbki": [[[20.86, 52.18], [20.89, 52.18], [20.89, 52.21], [20.86, 52.21], [20.86, 52.18]]],
        "Skorosze": [[[20.89, 52.18], [20.92, 52.18], [20.92, 52.21], [20.89, 52.21], [20.89, 52.18]]],
    },
}


@pytest.fixture(autouse=True)
def ursus_rules(monkeypatch):
    """Testy geometrii pochodzą z wersji dla Ursusa: ulice-wyjątki i obszary jak tam."""
    from pipeline import config
    monkeypatch.setattr(config, "STREETS_OUTSIDE_OK", ["Połczyńska", "Gierdziejewskiego"])
    monkeypatch.setattr(config, "MSI_ORDER", ["Gołąbki", "Szamoty", "Niedźwiadek", "Czechowice", "Skorosze"])
    monkeypatch.setattr(config, "MSI_CROSSINGS", [{"ulice": ["Gierdziejewskiego", "Połczyńska"], "msi": "Gołąbki"}])


@pytest.fixture
def gaz():
    return geo.Gazetteer(FAKE, {"pomijaj": [{"ulica": "Plac Czerwca 1976 r.", "numer": "1"}]})
