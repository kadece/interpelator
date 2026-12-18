"""Testy modulu rad dzielnic: statusy, parser listy BIP, payload strony."""
import json

from pipeline import config, dzielnice


def test_status_normalizacja():
    assert dzielnice._status("Nie udzielono") == "nie udzielono"
    assert dzielnice._status("nie udzielono") == "nie udzielono"
    assert dzielnice._status("Udzielono") == "udzielono"
    assert dzielnice._status("odpowiedź udzielona") == "udzielono"
    assert dzielnice._status("") == ""
    assert dzielnice._status(None) == ""


LIST_HTML = """
<ul>
<li class="search-entry-list-item">
  <a href="https://bip.warszawa.pl/web/test/-/jan-kowalski-interpelacja-nr-12">
    <div class="search-entry-data-row"><span class="search-entry-data-label">Numer</span><dd>12</dd></div>
    <div class="search-entry-data-row"><span class="search-entry-data-label">Data</span><dd>2026-12-01</dd></div>
    <div class="search-entry-data-row"><span class="search-entry-data-label">W sprawie</span><dd>remontu chodnika</dd></div>
    <div class="search-entry-data-row"><span class="search-entry-data-label">Radny/a</span><dd>Kowalski Jan</dd></div>
    <div class="search-entry-data-row"><span class="search-entry-data-label">Klub</span><dd>Klub Radnych KO</dd></div>
    <div class="search-entry-data-row"><span class="search-entry-data-label">Odpowiedź</span><dd>Nie udzielono</dd></div>
    <div class="search-entry-data-row"><span class="search-entry-data-label">Data udostępnienia</span><dd>2026-12-03</dd></div>
  </a>
</li>
<li class="search-entry-list-item">
  <a href="https://bip.warszawa.pl/web/test/-/anna-nowak-zapytanie-nr-7">
    <div class="search-entry-data-row"><span class="search-entry-data-label">Numer</span><dd>7</dd></div>
    <div class="search-entry-data-row"><span class="search-entry-data-label">Data</span><dd>2026-11-20</dd></div>
    <div class="search-entry-data-row"><span class="search-entry-data-label">Odpowiedź</span><dd>Udzielono</dd></div>
  </a>
</li>
</ul>
"""


def test_parse_list_page_full_pola():
    total, docs = dzielnice.parse_list_page_full(LIST_HTML, "/web/test/-/")
    assert len(docs) == 2
    first = docs[0]
    # id to slug z adresu BIP (numeracja dzielnic bywa restartowana — "typ-numer" kolizyjny)
    assert first["id"] == "jan-kowalski-interpelacja-nr-12"
    assert first["typ"] == "interpelacja"
    assert first["numer"] == 12
    assert first["data"] == "2026-12-01"
    assert first["temat"] == "remontu chodnika"
    assert first["radny"] == "Kowalski Jan"
    assert first["klub"] == "Klub Radnych KO"
    assert first["status"] == "nie udzielono"
    assert first["data_udostepnienia"] == "2026-12-03"
    assert first["url_bip"] == "https://bip.warszawa.pl/web/test/-/jan-kowalski-interpelacja-nr-12"
    second = docs[1]
    assert second["id"] == "anna-nowak-zapytanie-nr-7"
    assert second["typ"] == "zapytanie"
    assert second["status"] == "udzielono"


def test_szablon_dzielnicy_ma_modul_statystyk():
    """Strona dzielnicy ma blok statystyk jak widok Rady Warszawy."""
    html = (config.REPO_ROOT / "templates" / "dzielnica.html").read_text(encoding="utf-8")
    for element_id in ("stats", "stats-sum", "stats-body", "chart-time", "chart-klub",
                       "chart-radny", "radny-all", "tip"):
        assert 'id="%s"' % element_id in html, element_id


def test_parse_list_page_full_pomija_obce_linki():
    html = LIST_HTML + '<li class="search-entry-list-item"><a href="https://example.pl/inny">x</a></li>'
    _, docs = dzielnice.parse_list_page_full(html, "/web/test/-/")
    assert len(docs) == 2


def test_payload_zawsze_ma_pts_i_pomija_puste(tmp_path, monkeypatch):
    monkeypatch.setattr(dzielnice, "DATA_DIR", tmp_path)
    docs = [{
        "id": "jan-kowalski-interpelacja-nr-1", "slug": "jan-kowalski-interpelacja-nr-1",
        "typ": "interpelacja", "numer": 1, "data": "2026-12-01",
        "temat": "t", "radny": "r", "klub": "", "status": "", "url_bip": "https://x",
        "lokalizacje": [{"lat": 52.1, "lon": 21.0}, {"lat": None}],
    }]
    payload = dzielnice._payload("Test", "test", docs)
    record = payload["dokumenty"][0]
    assert record["pts"] == [[52.1, 21.0]]
    # puste klub -> jawne "Niezrzeszeni" (decyzja opiekuna); status pusty pomijany
    assert record["klub"] == "Niezrzeszeni" and "status" not in record
    assert payload["dzielnica"] == "Test"
    # roundtrip zapisu/odczytu
    dzielnice.save_documents("test", docs)
    loaded = dzielnice.load_documents("test")
    assert loaded[0]["id"] == "jan-kowalski-interpelacja-nr-1"
    assert json.loads((tmp_path / "test.json").read_text(encoding="utf-8"))[0]["numer"] == 1
