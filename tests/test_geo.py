from pipeline import geo


def locate(gaz, temat, tresc=""):
    document = {"id": "x", "temat": temat, "tresc": tresc}
    geo.locate(document, gaz, use_llm=False)
    return document


def test_address_with_number(gaz):
    doc = locate(gaz, "progu wyspowego na ulicy Henryka Brodatego, w pobliżu numeru 55")
    assert doc["lokalizacja_status"] == "ok"
    point = doc["lokalizacje"][0]
    assert point["precyzja"] == "adres"
    assert abs(point["lat"] - 52.1901) < 1e-4 and abs(point["lon"] - 20.893) < 1e-4


def test_street_only_lands_in_the_middle_on_the_street(gaz):
    doc = locate(gaz, "remontu chodnika na ul. Brodatego")
    point = doc["lokalizacje"][0]
    assert point["precyzja"] == "ulica"
    # oś ulicy: lat 52.19; połowa długości odcinka 20.87-20.90 -> 20.885
    assert abs(point["lat"] - 52.19) < 1e-5
    assert abs(point["lon"] - 20.885) < 1e-4


def test_inflected_street_name(gaz):
    doc = locate(gaz, "oznakowania na ulicy Regulskiej")
    assert doc["lokalizacje"][0]["nazwa"] == "Regulska"
    assert abs(doc["lokalizacje"][0]["lat"] - 52.19) < 1e-4


def test_intersection(gaz):
    doc = locate(gaz, "przejścia dla pieszych na skrzyżowaniu ulic Brodatego i Regulskiej")
    point = doc["lokalizacje"][0]
    assert point["precyzja"] == "skrzyzowanie"
    assert abs(point["lat"] - 52.19) < 1e-5 and abs(point["lon"] - 20.88) < 1e-5


def test_unknown_number_falls_back_to_nearest_same_parity(gaz):
    doc = locate(gaz, "zieleni przy ul. Regulskiej 12")
    point = doc["lokalizacje"][0]
    assert point["precyzja"] == "adres_przyblizony"


def test_exception_street_outside_border_is_allowed_near_border(gaz):
    doc = locate(gaz, "ekranów akustycznych przy ul. Połczyńskiej")
    point = doc["lokalizacje"][0]
    assert point["nazwa"] == "Połczyńska"
    # połowa odcinka PRZY GRANICY Ursusa, a nie całej ulicy (która ciągnie się 20.70-21.00)
    assert 20.86 < point["lon"] < 20.92


def test_exception_matches_name_with_first_name(gaz):
    doc = locate(gaz, "wiaduktu w ciągu ulicy Gierdziejewskiego")
    assert doc["lokalizacja_status"] == "ok"


def test_street_outside_ursus_is_rejected(gaz):
    doc = locate(gaz, "dziur na ul. Ryżowej")
    assert doc["lokalizacje"] == []
    assert doc["lokalizacja_status"] == "nierozpoznane"
    assert doc["lokalizacja_problemy"]


def test_no_place_means_no_point(gaz):
    doc = locate(gaz, "projektu budżetu dzielnicy na 2025 rok")
    assert doc["lokalizacje"] == []
    assert doc["lokalizacja_status"] == "brak"


def test_council_letterhead_address_is_skipped(gaz):
    doc = locate(gaz, "harmonogramu sesji", "Urząd Dzielnicy Ursus, pl. Czerwca 1976 r. 1, 02-495 Warszawa")
    assert doc["lokalizacje"] == []


def test_street_name_with_digit(gaz):
    doc = locate(gaz, "ruchu jednokierunkowego na ul. Posag 7 Panien")
    assert doc["lokalizacje"][0]["nazwa"] == "Posag 7 Panien"


def test_llm_style_mentions_resolve(gaz):
    cases = [
        ({"rodzaj": "obiekt", "nazwa": "SP nr 2"}, "obiekt"),
        ({"rodzaj": "skrzyzowanie", "ulica": "Henryka Brodatego", "ulica2": "Regulska"}, "skrzyzowanie"),
        ({"rodzaj": "adres", "ulica": "Brodatego", "numer": "55"}, "adres"),
        ({"rodzaj": "adres", "ulica": "Brodatego", "numer": "999"}, "ulica"),
    ]
    for mention, precision in cases:
        point, problem = geo.resolve_mention(mention, gaz, "llm")
        assert point is not None, (mention, problem)
        assert point["precyzja"] == precision, mention


def test_area_only_used_when_nothing_more_precise(gaz):
    document = {"id": "y", "temat": "t", "tresc": "Proszę o remont ul. Regulska.", "lok_hash": None}
    document["lok_hash"] = geo.text_hash(document)
    document["lok_wzmianki"] = [{"rodzaj": "obszar", "nazwa": "Gołąbki"},
                                {"rodzaj": "ulica", "ulica": "Regulska"}]
    document["lok_wzmianki_zrodlo"] = "llm"
    geo.locate(document, gaz, use_llm=False)
    assert [p["precyzja"] for p in document["lokalizacje"]] == ["ulica"]


def test_points_all_inside_or_exception(gaz):
    for temat in ["ul. Regulskiej", "ul. Brodatego 55", "ul. Połczyńskiej", "ul. Ryżowej"]:
        for point in locate(gaz, temat)["lokalizacje"]:
            xy = geo.to_xy(point["lon"], point["lat"])
            assert gaz.inside(xy) or gaz.distance_to_border(xy) <= 400


def test_object_name_contained_in_mention(gaz):
    point, problem = geo.resolve_mention({"rodzaj": "obiekt", "nazwa": "teren przy Szkoła Podstawowa nr 2 im. Jana Kowalskiego"}, gaz, "llm")
    assert point is not None and point["precyzja"] == "obiekt"
    point, problem = geo.resolve_mention({"rodzaj": "obiekt", "nazwa": "Szkoła Podstawowa nr 21"}, gaz, "llm")
    assert point is None


def _fake(**changes):
    data = dict(__import__("tests.conftest", fromlist=["FAKE"]).FAKE)
    data.update(changes)
    return data


def test_initial_and_roman_numeral_in_street_name():
    streets = dict(_fake()["ulice"])
    streets["Henryka I Brodatego"] = streets.pop("Henryka Brodatego")
    streets["Królowej Bony"] = [[[20.89, 52.18], [20.89, 52.20]]]
    gaz = geo.Gazetteer(_fake(ulice=streets, adresy=[
        {"ulica": "Henryka I Brodatego", "numer": "53", "lat": 52.1901, "lon": 20.875}]))
    doc = locate(gaz, "lustra na rogu ul. Królowej Bony i ul. H. Brodatego")
    assert [p["precyzja"] for p in doc["lokalizacje"]] == ["skrzyzowanie"]
    assert abs(doc["lokalizacje"][0]["lon"] - 20.89) < 1e-5
    doc = locate(gaz, "siłowni w rejonie ul. Henryka Brodatego 53")
    assert doc["lokalizacje"][0]["precyzja"] == "adres"
    # samotne "i" na końcu frazy to spójnik, nie inicjał
    assert gaz.match_street("i", strict=True) is None


def test_crossing_of_two_exception_streets_further_outside():
    streets = dict(_fake()["ulice"])
    # przecięcie ok. 890 m za północną granicą (52.21)
    streets["Połczyńska"] = [[[20.80, 52.218], [20.95, 52.218]]]
    streets["Feliksa Gierdziejewskiego"] = [[[20.905, 52.225], [20.905, 52.205]]]
    gaz = geo.Gazetteer(_fake(ulice=streets))
    doc = locate(gaz, "sygnalizacji na skrzyżowaniu ul. Gierdziejewskiego i Połczyńskiej")
    assert [p["precyzja"] for p in doc["lokalizacje"]] == ["skrzyzowanie"]
    assert abs(doc["lokalizacje"][0]["lat"] - 52.218) < 1e-5
    # obszar MSI z config.MSI_CROSSINGS (Gołąbki), choć punkt leży bliżej wschodnich "Skoroszy"
    assert doc["msi"] == ["Gołąbki"]
    other = locate(gaz, "przejścia na skrzyżowaniu ulic Brodatego i Regulskiej")
    assert other["msi"] == ["Gołąbki"]  # zwykłe skrzyżowanie: nadal z położenia (lon 20.88)
    # sama ulica nadal tylko do BORDER_TOLERANCE_M od granicy
    for point in locate(gaz, "ekranów przy ul. Połczyńskiej")["lokalizacje"]:
        assert gaz.distance_to_border(geo.to_xy(point["lon"], point["lat"])) <= 400


def test_dictionary_finds_numbered_school_and_named_objects():
    gaz = geo.Gazetteer(_fake(obiekty=[
        {"nazwa": "Szkoła Podstawowa nr 2 im. Jana Kowalskiego", "rodzaj": "amenity=school", "lat": 52.20, "lon": 20.87},
        {"nazwa": 'Dom Kultury "Portiernia"', "rodzaj": "amenity=community_centre", "lat": 52.198, "lon": 20.887},
        {"nazwa": "Bank Domowy", "rodzaj": "amenity=bank", "lat": 52.19, "lon": 20.90},
    ]), {"miejsca": [{"nazwa": "Stacja Gołąbki", "aliasy": ["PKP Gołąbki"], "lat": 52.205, "lon": 20.865}]})
    doc = locate(gaz, "naprawy piłkochwytu na boisku w Szkole Podstawowej nr 2")
    assert [p["precyzja"] for p in doc["lokalizacje"]] == ["obiekt"]
    doc = locate(gaz, 'parkingu przed Domem Kultury "Portiernia"')
    assert doc["lokalizacje"][0]["nazwa"] == 'Dom Kultury "Portiernia"'
    doc = locate(gaz, "podjazdów na kładce PKP Gołąbki")
    assert doc["lokalizacje"][0]["nazwa"] == "Stacja Gołąbki"
    # banki, sklepy itp. nie są szukane w tekście
    assert locate(gaz, "wniosku do Banku Domowego")["lokalizacja_status"] == "brak"
    # numer musi się zgadzać
    assert locate(gaz, "boiska przy Szkole Podstawowej nr 21")["lokalizacja_status"] == "brak"


def test_shorter_object_name_inside_longer_is_not_a_second_place():
    gaz = geo.Gazetteer(_fake(obiekty=[
        {"nazwa": "Warszawa Ursus", "rodzaj": "railway=halt", "lat": 52.196, "lon": 20.905},
        {"nazwa": "Warszawa Ursus Niedźwiadek", "rodzaj": "railway=halt", "lat": 52.191, "lon": 20.87},
    ]))
    doc = locate(gaz, "przejścia przy wejściu na teren stacji PKP Warszawa Ursus Niedźwiadek "
                      "od strony ulicy Brodatego")
    names = [p["nazwa"] for p in doc["lokalizacje"]]
    assert "Warszawa Ursus Niedźwiadek" in names and "Warszawa Ursus" not in names
    # obszar z punktu stacji (zachodnie Gołąbki), a nie ze wszystkich obszarów ulicy Brodatego
    assert doc["msi"] == ["Gołąbki"]


def test_point_on_area_border_goes_to_area_named_in_text(gaz):
    # granica sztucznych obszarów na lon 20.89; punkt 30 m po stronie wschodnich "Skoroszy"
    point = {"nazwa": "Przystanek Gołąbki", "lat": 52.19, "lon": 20.8904, "precyzja": "obiekt"}
    assert gaz.msi_for_points([dict(point, nazwa="Przystanek X")]) == ["Skorosze"]
    assert gaz.msi_for_points([point]) == ["Gołąbki"]                     # nazwa miejsca
    assert gaz.msi_for_points([dict(point, nazwa="X")], ["Gołąbki"]) == ["Gołąbki"]  # obszar z tekstu
    far = dict(point, lon=20.91)                                            # ok. 1,4 km od granicy
    assert gaz.msi_for_points([far]) == ["Skorosze"]


def test_dictionary_mentions_refresh_after_dictionary_change(gaz):
    document = locate(gaz, "parkingu przed Domem Kultury Portiernia")
    assert document["lokalizacja_status"] == "brak"
    better = geo.Gazetteer(_fake(obiekty=[
        {"nazwa": "Dom Kultury Portiernia", "rodzaj": "amenity=community_centre", "lat": 52.198, "lon": 20.887}]))
    geo.locate(document, better, use_llm=False)
    assert document["lokalizacja_status"] == "ok"


def test_school_numbers_never_fuzzy_matched():
    data = dict(__import__("tests.conftest", fromlist=["FAKE"]).FAKE)
    data["obiekty"] = [{"nazwa": "Szkoła Podstawowa nr 14", "rodzaj": "amenity=school", "lat": 52.2, "lon": 20.87}]
    gaz = geo.Gazetteer(data)
    assert gaz.match_object("Szkoła Podstawowa nr 4") is None
    assert gaz.match_object("SP 14") is not None


def test_kind_with_polish_letters_is_intersection(gaz):
    point, problem = geo.resolve_mention(
        {"rodzaj": "skrzyżowanie", "ulica": "Regulska", "ulica2": "Henryka Brodatego"}, gaz, "llm")
    assert problem is None and point["precyzja"] == "skrzyzowanie"


def _mini_gaz(*names):
    data = dict(FAKE_MINI)
    data["ulice"] = {name: [[[20.87 + 0.002 * i, 52.19], [20.875 + 0.002 * i, 52.19]]] for i, name in enumerate(names)}
    return geo.Gazetteer(data, {})


FAKE_MINI = {"wersja": "t", "granica": [[[20.86, 52.18], [20.92, 52.18], [20.92, 52.21], [20.86, 52.21], [20.86, 52.18]]],
             "adresy": [], "obiekty": [], "osiedla": []}


def test_typo_in_genitive_matches_adjective_street():
    gaz = _mini_gaz("Giserska", "Kolorowa", "Herbu Oksza")
    assert gaz.match_street("Gieserskiej") == "giserska"
    assert gaz.match_street("Kolorowej") == "kolorowa"
    assert gaz.match_street("Gierdziejewskiego") is None  # nic podobnego - bez zgadywania


def test_fuzzy_stays_ambiguous_between_similar_streets():
    gaz = _mini_gaz("Dzieci Warszawy", "Warszawska")
    assert gaz.match_street("Warszawskiej") == "warszawska"


def test_whole_district_mention_has_no_point_but_sets_filter(gaz):
    # "Gołąbki" jest w danych testowych i dzielnicą ("msi"), i osiedlem: cała dzielnica -> bez punktu
    point, problem = geo.resolve_mention({"rodzaj": "obszar", "nazwa": "Gołąbki"}, gaz, "llm")
    assert point is None and problem is None
    doc = {"id": "t", "temat": "x", "tresc": "y", "lok_wzmianki_zrodlo": "llm",
           "lok_wzmianki": [{"rodzaj": "dzielnica", "nazwa": "Skorosze"}]}
    doc["lok_hash"] = geo.text_hash(doc)
    geo.locate(doc, gaz, use_llm=False)
    assert doc["lokalizacje"] == [] and doc["lokalizacja_status"] == "brak"
    assert doc["obszary"] == ["Skorosze"]


def test_district_names_with_inflection(gaz):
    assert gaz.msi_by_name("dzielnica Skorosze") == "Skorosze"
    assert gaz.msi_by_name("Nieznane") is None


def test_obszar_falls_back_to_object_and_street(gaz):
    # wzmianka "obszar", a nazwa to obiekt z OSM albo ulica (bez zgadywania - ścisła nazwa)
    point, problem = geo.resolve_mention({"rodzaj": "obszar", "nazwa": "Szkoła Podstawowa nr 2"}, gaz, "llm")
    assert problem is None and point["nazwa"].startswith("Szkoła Podstawowa nr 2")
    assert point["precyzja"] == "obiekt"
    point, problem = geo.resolve_mention({"rodzaj": "obszar", "nazwa": "Posag 7 Panien"}, gaz, "llm")
    assert problem is None and point["nazwa"] == "Posag 7 Panien" and point["precyzja"] == "ulica"


def test_obiekt_falls_back_to_area_and_street(gaz):
    # wzmianka "obiekt", a nazwa to osiedle albo ulica ("Plac Zbawiciela" bywa ulicą w OSM)
    point, problem = geo.resolve_mention({"rodzaj": "obiekt", "nazwa": "Gołąbki"}, gaz, "llm")
    assert problem is None and point["nazwa"] == "Gołąbki" and point["precyzja"] == "obszar"
    point, problem = geo.resolve_mention({"rodzaj": "obiekt", "nazwa": "Regulska"}, gaz, "llm")
    assert problem is None and point["nazwa"] == "Regulska" and point["precyzja"] == "ulica"


def test_ulica_falls_back_to_manual_place():
    # "ulica" z modelu bywa miejscem z config/miejsca.yml ("Plac Defilad")
    from tests.conftest import FAKE
    places = {"miejsca": [{"nazwa": "Dom Kultury Portiernia", "aliasy": ["Portiernia"],
                           "lat": 52.19, "lon": 20.87}], "pomijaj": []}
    gaz = geo.Gazetteer(FAKE, places)
    point, problem = geo.resolve_mention({"rodzaj": "ulica", "ulica": "Portiernia"}, gaz, "llm")
    assert problem is None and point["nazwa"] == "Dom Kultury Portiernia"
    assert point["precyzja"] == "obiekt"
    # nieznana ulica nadal bez punktu - fallback nie zgaduje
    point, problem = geo.resolve_mention({"rodzaj": "ulica", "ulica": "Nieznana Ulica"}, gaz, "llm")
    assert point is None and problem.startswith("nieznana ulica")


def test_vague_obszar_stays_flagged(gaz):
    point, problem = geo.resolve_mention({"rodzaj": "obszar", "nazwa": "cała Warszawa"}, gaz, "llm")
    assert point is None and problem == "nieznany obszar: cała Warszawa"


def _mini_gaz_with_rondo():
    # rondo jako zamknięta pętla; "Testowa" biegnie obok i NIE przecina pętli
    data = dict(FAKE_MINI)
    ring = [[20.89, 52.20], [20.90, 52.20], [20.90, 52.21], [20.89, 52.21], [20.89, 52.20]]
    ring2 = [[20.88, 52.19], [20.885, 52.19], [20.885, 52.195], [20.88, 52.195], [20.88, 52.19]]
    data["ulice"] = {
        "Rondo ONZ": [ring],
        "Rondo Kazimierza Pelczara": [ring2],
        "Testowa": [[[20.86, 52.195], [20.93, 52.195]]],
    }
    return geo.Gazetteer(data, {})


def test_rondo_jako_obiekt_ma_srodek_petli():
    gaz = _mini_gaz_with_rondo()
    point, problem = geo.resolve_mention({"rodzaj": "obiekt", "nazwa": "Rondo ONZ"}, gaz, "llm")
    assert problem is None and point["nazwa"] == "Rondo ONZ"
    assert abs(point["lat"] - 52.205) < 0.001 and abs(point["lon"] - 20.895) < 0.001


def test_skrzyzowanie_z_rondem_daje_srodek_petli():
    gaz = _mini_gaz_with_rondo()
    point, problem = geo.resolve_mention(
        {"rodzaj": "skrzyzowanie", "ulica": "Testowa", "ulica2": "Rondo ONZ"}, gaz, "llm")
    assert problem is None and point["nazwa"] == "Rondo ONZ"
    assert abs(point["lat"] - 52.205) < 0.001 and abs(point["lon"] - 20.895) < 0.001


def test_rondo_ktore_nie_istnieje_nadal_bez_punktu():
    gaz = _mini_gaz_with_rondo()
    point, problem = geo.resolve_mention({"rodzaj": "obiekt", "nazwa": "Rondo Nieistniejące"}, gaz, "llm")
    assert point is None and problem == "nieznany obiekt: Rondo Nieistniejące"


def test_rondo_nie_lapie_innego_nazwiska():
    # "rondo Jana Kazimierza" nie może spaść na "Rondo Kazimierza Pelczara"
    gaz = _mini_gaz_with_rondo()
    point, problem = geo.resolve_mention({"rodzaj": "obiekt", "nazwa": "Rondo Jana Kazimierza"}, gaz, "llm")
    assert point is None and problem == "nieznany obiekt: Rondo Jana Kazimierza"

def _wesola_gaz():
    # sztuczna mapa: "Gołąbki" na zachód od lon 20.89, "Wesoła" na wschód;
    # ul. Tadeusza Kościuszki biegnie przez obie dzielnice (jak w realnej Wesołej duplikaty)
    import copy
    from tests.conftest import FAKE
    data = copy.deepcopy(FAKE)
    data["msi"] = {
        "Gołąbki": [[[20.86, 52.18], [20.89, 52.18], [20.89, 52.21], [20.86, 52.21], [20.86, 52.18]]],
        "Wesoła": [[[20.89, 52.18], [20.92, 52.18], [20.92, 52.21], [20.89, 52.21], [20.89, 52.18]]],
    }
    data["ulice"]["Tadeusza Kościuszki"] = [[[20.87, 52.20], [20.89, 52.20]], [[20.89, 52.20], [20.91, 52.20]]]
    return geo.Gazetteer(data, {})


def test_wesola_rule_street_avoids_wesola_without_mention():
    gaz = _wesola_gaz()
    key = gaz.match_street("Tadeusza Kościuszki")
    assert key == "tadeusza kosciuszki"
    # bez wykluczenia ulica biegnie przez obie dzielnice
    assert set(gaz.msi_for_street(key)) == {"Gołąbki", "Wesoła"}
    # reguła Wesoła: bez wzmianki o Wesołej bierzemy tylko odcinki spoza niej
    assert gaz.msi_for_street(key, exclude_msi=("Wesoła",)) == ["Gołąbki"]
    lon, lat = geo.to_lonlat(*gaz.street_midpoint(key, exclude_msi=("Wesoła",)))
    assert lon < 20.89


def test_wesola_rule_via_locate_text():
    gaz = _wesola_gaz()
    tresc = ("RADNY MIASTA STOŁECZNEGO WARSZAWY\nadres do korespondencji: Al. Jerozolimskie 44, 00-024 Warszawa\n\n"
             "Proszę o trasę rowerową wzdłuż ul. T. Kościuszki.")
    doc = {"id": "t", "temat": "ścieżki rowerowe", "tresc": tresc, "lok_wzmianki_zrodlo": "llm",
           "lok_wzmianki": [{"rodzaj": "ulica", "ulica": "Tadeusza Kościuszki"}]}
    doc["lok_hash"] = geo.text_hash(doc)
    geo.locate(doc, gaz, use_llm=False)
    assert doc["lokalizacje"] and doc["lokalizacje"][0]["lon"] < 20.89
    assert doc["msi"] == ["Gołąbki"]
    # gdy pismo wprost wspomina o Wesołej - wolno tam wejść
    doc2 = dict(doc, tresc=tresc + " Dotyczy odcinka w Wesołej.")
    doc2["lok_hash"] = geo.text_hash(doc2)
    geo.locate(doc2, gaz, use_llm=False)
    assert "Wesoła" in doc2["msi"]


def test_strip_letterhead_removes_council_addresses():
    text = ("RADNY MIASTA STOŁECZNEGO WARSZAWY\npl. Defilad 1, 00-901 Warszawa\n"
            "adres do korespondencji: Al. Jerozolimskie 44, 00-024 Warszawa\n\nW sprawie Dworca Centralnego.")
    stripped = geo.strip_letterhead(text)
    assert "jerozolimskie" not in stripped.lower()
    assert "defilad" not in stripped.lower()
    assert "Dworca Centralnego" in stripped


def test_letterhead_mentions_are_dropped_but_real_places_stay():
    doc = {"temat": "postoje taxi przy Dworcu Centralnym",
           "tresc": ("pl. Defilad 1, 00-901 Warszawa\nadres do korespondencji: Al. Jerozolimskie 44, 00-024 Warszawa\n\n"
                     "Problem mafii taksówkowej w rejonie Dworca Centralnego.")}
    mentions = [
        {"rodzaj": "obiekt", "nazwa": "Dworzec Centralny"},
        {"rodzaj": "ulica", "ulica": "Aleje Jerozolimskie"},
        {"rodzaj": "skrzyzowanie", "ulica": "Aleje Jerozolimskie", "ulica2": "Emilii Plater"},
    ]
    kept = geo.filter_letterhead_mentions(doc, mentions)
    assert kept == [{"rodzaj": "obiekt", "nazwa": "Dworzec Centralny"}]


def test_locate_drops_letterhead_only_mentions(gaz):
    doc = {"id": "t", "temat": "budżet miasta",
           "tresc": "adres do korespondencji: Al. Jerozolimskie 44, 00-024 Warszawa\n\nUchwała budżetowa.",
           "lok_wzmianki_zrodlo": "llm",
           "lok_wzmianki": [{"rodzaj": "ulica", "ulica": "Aleje Jerozolimskie"}]}
    doc["lok_hash"] = geo.text_hash(doc)
    geo.locate(doc, gaz, use_llm=False)
    assert doc["lokalizacje"] == []
    assert doc["lokalizacja_status"] == "brak"


def test_skarpa_is_not_warszawska():
    from tests.conftest import FAKE
    data = dict(FAKE, ulice={"Warszawska": [[[20.88, 52.19], [20.90, 52.19]]]})
    gaz = geo.Gazetteer(data)
    for kind, field in (("ulica", "ulica"), ("obszar", "nazwa"), ("obiekt", "nazwa")):
        point, _ = geo.resolve_mention({"rodzaj": kind, field: "Skarpa Warszawska"}, gaz, "llm")
        assert point is None
    assert locate(gaz, "remont ul. Warszawskiej w Ursusie")["lokalizacje"][0]["nazwa"] == "Warszawska"
    assert not locate(gaz, "parking przy metrze", "Do Warszawy ulicą Warszawską dojeżdżają kierowcy")["lokalizacje"]


def test_ursus_and_ursynow_are_different(gaz):
    points = [{"nazwa": "Urząd Dzielnicy Ursus", "lat": 52.2, "lon": 20.89},
              {"nazwa": "Urząd Dzielnicy Ursynów", "lat": 52.15, "lon": 21.05}]
    assert geo.verified_points({"temat": "Urząd Dzielnicy Ursynów"}, points, gaz) == points[1:]
    assert geo.verified_points({"temat": "Ursus i Ursynów"}, points, gaz) == points


def test_old_district_points_and_manual_override(gaz):
    doc = {"dzielnica": "Ursus", "tresc": "Pl. Czerwca 1976 r. nr 1", "temat": "remont placu zabaw"}
    pts = [{"nazwa": "Czerska 1", "lat": 52.2, "lon": 21.04},
           {"nazwa": "Zabawna", "lat": 52.17, "lon": 21.16}]
    assert not geo.verified_points(doc, pts, gaz)
    assert geo.verified_points(dict(doc, lokalizacja_status="reczna"), pts, gaz) == pts
    assert geo.verified_points(dict(doc, temat="remont ul. Czerskiej 1 i Zabawnej"), pts, gaz) == pts


def test_local_object_requires_unique_match():
    from tests.conftest import FAKE
    def resolve(local_count):
        local = {"nazwa": "Tężnia solankowa", "lat": 52.19, "lon": 20.88}
        far = dict(local, lat=52.22, lon=21.16)
        gaz = geo.Gazetteer(dict(FAKE, msi={"Ursus": FAKE["granica"]},
                                 obiekty=[far] + [local] * local_count))
        return geo.verified_points({"dzielnica": "Ursus"}, [far], gaz)
    assert resolve(1)[0]["lon"] == 20.88
    assert not resolve(2)


def test_warszawska_is_not_a_suffix_fallback():
    gaz = _mini_gaz("Warszawska", "Bitwy Warszawskiej 1920 roku", "Zielonej Gęsi")
    assert gaz.match_street("Bitwy Warszawskiej") == "bitwy warszawskiej 1920"
    assert gaz.match_street("Warszawskiej") == "warszawska"
    assert gaz.match_street("Zielona Gęś") == "zielonej gesi"
    assert gaz.match_street("Cytadeli Warszawskiej") is None
    assert _mini_gaz("Warszawska").match_street("Bitwy Warszawskiej") is None
    points = [{"nazwa": "Warszawska", "lat": 52.19, "lon": 20.89}]
    assert not geo.verified_points({"temat": "Cytadela Warszawska"}, points, gaz)
    assert geo.verified_points({"temat": "Cytadela Warszawska i ul. Warszawska"}, points, gaz) == points


def test_recover_road_from_title_without_mutating_saved_mentions():
    gaz = _mini_gaz("Dolina Służewiecka", "Warszawska")
    for title, expected in [("hałasu wzdłuż Doliny Służewieckiej", ["Dolina Służewiecka"]),
                            ("zieleni w parku Dolinka Służewska", [])]:
        doc = {"temat": title, "lok_wzmianki_zrodlo": "llm", "lok_wzmianki": []}
        doc["lok_hash"] = geo.text_hash(doc)
        for _ in range(2):
            geo.locate(doc, gaz, use_llm=False)
            assert [p["nazwa"] for p in doc["lokalizacje"]] == expected
            assert doc["lok_wzmianki"] == []


def test_two_nearby_stop_numbers_are_distinct():
    data = dict(FAKE_MINI, obiekty=[
        {"nazwa": "Sympatyczna 0" + str(i), "rodzaj": "highway=bus_stop",
         "lat": 52.19 + i * .0001, "lon": 20.88} for i in [1, 2]])
    doc = {"temat": "wiaty na przystankach", "lok_wzmianki_zrodlo": "llm",
           "lok_wzmianki": [{"rodzaj": "obiekt", "nazwa": m["nazwa"]} for m in data["obiekty"]]}
    doc["lok_hash"] = geo.text_hash(doc)
    geo.locate(doc, geo.Gazetteer(data), use_llm=False)
    assert [p["nazwa"] for p in doc["lokalizacje"]] == ["Sympatyczna 01", "Sympatyczna 02"]


def test_manual_border_exception_is_local_to_one_object():
    item = {"nazwa": "Warszawa Gołąbki", "lat": 52.21015, "lon": 20.88}
    other = dict(item, nazwa="Po drugiej stronie")
    gaz = geo.Gazetteer(FAKE_MINI, {"miejsca": [dict(item, tolerancja_granicy_m=25), other]})
    for name, ok in [(item["nazwa"], True), (other["nazwa"], False)]:
        point, _ = geo.resolve_mention({"rodzaj": "obiekt", "nazwa": name}, gaz, "llm")
        assert bool(point) is ok


def test_na_skraju_is_the_development_and_not_an_intersection():
    gaz = _mini_gaz("Na Skraju", "Warszawska", "Henryka Brodatego")
    doc = {"dzielnica": "Ursus", "temat": "inwestycja Na Skraju przy ul. Brodatego",
           "tresc": "dojazd od strony ul. Warszawskiej", "lok_wzmianki_zrodlo": "llm",
           "lok_wzmianki": [{"rodzaj": "obszar", "nazwa": "Na Skraju"},
                             {"rodzaj": "skrzyzowanie", "ulica": "Brodatego", "ulica2": "Warszawska"},
                             {"rodzaj": "ulica", "ulica": "Brodatego"}]}
    doc["lok_hash"] = geo.text_hash(doc)
    geo.locate(doc, gaz, use_llm=False)
    assert [p["nazwa"] for p in doc["lokalizacje"]] == ["Henryka Brodatego"]
    assert len(doc["lok_wzmianki"]) == 3
