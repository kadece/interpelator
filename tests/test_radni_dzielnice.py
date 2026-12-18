"""Testy slownika i parsera radnych dzielnic (pipeline/radni_dzielnice.py)."""
import pytest

from pipeline import dzielnice, radni_dzielnice


def test_kolejnosc_imion_i_nazwiska():
    assert radni_dzielnice.parse_radny("Jarosław Oborski", "bemowo") == (["Oborski Jarosław"], [])
    assert radni_dzielnice.parse_radny("Oborski Jarosław", "bemowo") == (["Oborski Jarosław"], [])


def test_myslnik_w_nazwisku():
    # 'Przychodzień-Schmidt' i 'Przychodzień Schmidt' to te same tokeny
    assert radni_dzielnice.parse_radny("Przychodzień Schmidt Ewa", "bemowo") == (["Przychodzień-Schmidt Ewa"], [])
    assert radni_dzielnice.parse_radny("Przychodzień-Schmidt Ewa", "bemowo") == (["Przychodzień-Schmidt Ewa"], [])


def test_pismo_zbiorowe_kilka_osob():
    names, leftover = radni_dzielnice.parse_radny("Oborski Jarosław Sylwestrzak Marta", "bemowo")
    assert leftover == []
    assert sorted(names) == ["Oborski Jarosław", "Sylwestrzak Marta"]


def test_dwie_osoby_z_tym_samym_imieniem():
    # Regresja: greedy 'najdluzszy alias' dopasowywal 'Antosiuk Maciej' dwa razy
    # i kradl token 'maciej' od Mackiewicza; najrzadszy token musi wystarczyc.
    raw = "Antosiuk Maciej Antosiuk Piotr Błaszczyk Łukasz Mackiewicz Maciej Pomianowski Antoni"
    names, leftover = radni_dzielnice.parse_radny(raw, "ursynow")
    assert leftover == []
    assert sorted(names) == ["Antosiuk Maciej", "Antosiuk Piotr", "Błaszczyk Łukasz",
                             "Mackiewicz Maciej", "Pomianowski Antoni"]


def test_polaczone_warianty_jednej_osoby():
    # Chojnowski = Wojciech Maciej Chojnowski (zweryfikowane); Slaski = Piotr Cezary
    assert radni_dzielnice.parse_radny("Chojnowski Maciej", "srodmiescie") == (["Chojnowski Wojciech Maciej"], [])
    assert radni_dzielnice.parse_radny("Chojnowski Wojciech", "srodmiescie") == (["Chojnowski Wojciech Maciej"], [])
    assert radni_dzielnice.parse_radny("Ślaski Piotr", "bielany") == (["Ślaski Piotr Cezary"], [])
    assert radni_dzielnice.parse_radny("Mioduszewska Karolina", "ursynow") == (["Mioduszewska Karolina Anna"], [])


def test_podwojne_imie_jako_alias():
    assert radni_dzielnice.parse_radny("Pieniek Daniel Tomasz", "bielany") == (["Pieniek Daniel"], [])


def test_nieznany_fragment_zostaje_leftover():
    names, leftover = radni_dzielnice.parse_radny("Oborski Jarosław Kowalski Jan", "bemowo")
    assert names == ["Oborski Jarosław"]
    assert leftover == ["Kowalski", "Jan"]


def test_skrot_klubu_przy_radnym():
    assert radni_dzielnice.skrot_dla("Ojrzanowski Mikołaj", "bemowo") == "KO"
    assert radni_dzielnice.skrot_dla("Sosnowski Andrzej", "bemowo") == "PiS"
    assert radni_dzielnice.skrot_dla("Daukszewicz Krzysztof", "ursus") == "BiZU"


@pytest.mark.parametrize("slug", [d["slug"] for d in dzielnice.load_dzielnice()])
def test_cale_dane_parsuja_sie_bez_reszty(slug):
    """Zaden surowy zapis 'radny' nie moze zostawic nieparsowanego fragmentu —
    nowa osoba lub nowy wariant w BIP wylapie ten test."""
    leftovers = {}
    for doc in dzielnice.load_documents(slug):
        raw = (doc.get("radny") or "").strip()
        if not raw:
            continue
        _, left = radni_dzielnice.parse_radny(raw, slug)
        if left:
            key = " ".join(left)
            leftovers[key] = leftovers.get(key, 0) + 1
    assert not leftovers, "Nieparsowane fragmenty w %s: %s" % (slug, leftovers)


def test_payload_ma_liste_radnych_i_meta_skrotow():
    docs = [{"id": "x", "radny": "Jarosław Oborski", "klub": "niezrzeszony", "lokalizacje": []}]
    payload = dzielnice._payload("Bemowo", "bemowo", docs)
    assert payload["dokumenty"][0]["radni"] == ["Oborski Jarosław"]
    assert payload["radni_meta"]["Oborski Jarosław"] == "niez."
    assert "radny" not in payload["dokumenty"][0]
