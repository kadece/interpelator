"""Testy ujednolicenia nazw klubow DZIELNICOWYCH (pipeline/kluby_dzielnice.py).

Modul klubow Rady m.st. Warszawy to pipeline/kluby.py — osobna domena.
"""
import pytest

from pipeline import dzielnice, kluby_dzielnice


def test_puste_pole_to_niezrzeszeni():
    # Decyzja opiekuna: puste pole klubu = radni niezrzeszeni.
    assert kluby_dzielnice.canonical("") == "Niezrzeszeni"
    assert kluby_dzielnice.canonical(None) == "Niezrzeszeni"
    assert kluby_dzielnice.canonical("   ") == "Niezrzeszeni"


def test_decyzje_opiekuna():
    assert kluby_dzielnice.canonical("Platforma Obywatelska") == "Koalicja Obywatelska"
    assert kluby_dzielnice.canonical("Radni Niezależni") == "Niezrzeszeni"
    assert kluby_dzielnice.canonical("Radni niezrzeszeni w klubach") == "Niezrzeszeni"
    assert kluby_dzielnice.canonical("Nieprzypisane") == "Niezrzeszeni"


def test_warianty_ko():
    for raw in (
        'Klub radnych "Koalicja Obywatelska"',
        'Klub Radnych Koalicji Obywatelskiej',
        'Klub Radnych „Koalicji Obywatelskiej” (KO)',
        'Klub Radnych Koalicji Obywatelskiej Dzielnicy Ochota',
        'Klub Radnych Koalicja Obywatelska Rembertów',
        'Koalicja Obywatelska',
        'Klub Radnych - Platforma. Nowoczesna. Koalicja Obywatelska',
    ):
        assert kluby_dzielnice.canonical(raw) == "Koalicja Obywatelska", raw


def test_warianty_pis_i_literowki():
    for raw in (
        'Klub Radnych "Prawo i Sprawiedliwość" (PiS)',
        'Klub Radnych Prawa i Sprawiedliwości',
        'Prawo i Sprawiedliwość',
        'Prawo I Sprawiedliwość',  # literowka: wielka litera I
        'Klub Radnych „Prawo i Sprawiedliwość"',  # mieszane cudzysłowy
    ):
        assert kluby_dzielnice.canonical(raw) == "Prawo i Sprawiedliwość", raw


def test_praga_polnoc_zmiany_nazwy_jeden_klub():
    # Ten sam klub, nazwa skracana w trakcie kadencji (sekwencja dat).
    warianty = (
        'Porozumienie dla Pragi/Nowa Lewica/Lewica Razem/Miasto Jest Nasze',
        'Porozumienie dla Pragi/Nowa Lewica/Miasto Jest Nasze',
        'Porozumienie dla Pragi/Nowa Lewica',
    )
    kanoniczne = {kluby_dzielnice.canonical(w) for w in warianty}
    assert len(kanoniczne) == 1


def test_wpis_wieloklubowy_dzielony_na_czesci():
    assert kluby_dzielnice.canonical('niezrzeszony, Klub Radnych "Koalicja Obywatelska"') == \
        "Niezrzeszeni, Koalicja Obywatelska"
    assert kluby_dzielnice.canonical('Klub Radnych "Koalicja Obywatelska", niezrzeszony') == \
        "Koalicja Obywatelska, Niezrzeszeni"


def test_przecinek_wewnatrz_nazwy_nie_dzieli():
    # Przecinek w srodku nazwy klubu — wpis w calosci ma pierwszenstwo.
    raw = 'Klub Radnych "Razem, Miasto Jest Nasze i Wspólne Jutro"'
    assert kluby_dzielnice.canonical(raw) == "Razem / Miasto Jest Nasze / Wspólne Jutro"


def test_nieznany_wariant_przechodzi_bez_zmian():
    assert kluby_dzielnice.canonical("Zupelnie Nowy Klub") == "Zupelnie Nowy Klub"


def test_nie_scalac_roznych_klubow():
    # Kluby lokalne o podobnych nazwach musza pozostac rozne.
    assert kluby_dzielnice.canonical('Klub Radnych Razem dla Wawra') != \
        kluby_dzielnice.canonical('Klub Radnych - Razem dla Wesołej')
    assert kluby_dzielnice.canonical('Klub Radnych "Bezpieczny i Zielony Ursus"') != \
        kluby_dzielnice.canonical('Stowarzyszenie Obywatelskie w Ursusie')


def test_kluby_lokalne_mapowania():
    assert kluby_dzielnice.canonical('Klub Radnych Stowarzyszenie Razem dla Białołęki') == "Razem dla Białołęki"
    assert kluby_dzielnice.canonical('Klub Radnych Stowarzyszenia „Razem dla Bielan”') == "Razem dla Bielan"
    assert kluby_dzielnice.canonical('Kolalicyjny Klub Radnych') == "Koalicyjny Klub Radnych"


@pytest.mark.parametrize("slug", [d["slug"] for d in dzielnice.load_dzielnice()])
def test_pokrycie_wszystkich_wartosci_z_danych(slug):
    """Kazda surowa wartosc 'klub' w danych musi byc obslugiwana: wpis
    w mapowaniu, swiadome pozostawienie albo wpis wieloklubowy zlozony
    z obslugiwanych czesci. Nowy niechlujny wariant w BIP wylapie ten test."""
    niepokryte = set()
    for doc in dzielnice.load_documents(slug):
        raw = doc.get("klub") or ""
        if not kluby_dzielnice._covered(raw):
            niepokryte.add(raw)
    assert not niepokryte, "Wartosci bez mapowania w %s: %s" % (slug, sorted(niepokryte))


def test_payload_uzywa_nazw_kanonicznych():
    docs = [{"id": "x", "klub": 'Klub radnych "Koalicja Obywatelska"', "lokalizacje": []}]
    payload = dzielnice._payload("Test", "test", docs)
    assert payload["dokumenty"][0]["klub"] == "Koalicja Obywatelska"
