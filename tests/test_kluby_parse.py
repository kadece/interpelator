from pipeline import fetch, gazetteer, kluby, parse


def test_club_patterns_do_not_match_inside_words():
    cfg = kluby.load_clubs()
    assert kluby.clubs_in_text("Klub Prawo i Sprawiedliwość", cfg) == ["PiS"]
    assert kluby.clubs_in_text("Klub Koalicja Obywatelska", cfg) == ["KO"]
    assert kluby.clubs_in_text("opis i zapis kolejki", cfg) == []


def test_lewica_clubs_are_told_apart():
    cfg = kluby.load_clubs()
    assert kluby.clubs_in_text("Klub Lewica - Miasto Jest Nasze", cfg) == ["Lewica-MJN"]
    assert kluby.clubs_in_text("Klub Lewica - Miasto Jest Nasze - Razem", cfg) == ["Lewica-Razem"]
    assert kluby.clubs_in_text("Klub Lewica - Miasto Jest Nasze - Wspólne Jutro", cfg) == ["Lewica-MJN"]
    assert kluby.clubs_in_text("Niezrzeszeni", cfg) == []  # niezrzeszeni -> grupa "inne"


def test_group_letter_gets_group_author():
    document = {"slug": "grupa-radnych-interpelacja-nr-1300", "radny": None,
                "klub": "Klub Koalicja Obywatelska", "data": "2026-10-05"}
    kluby.assign(document, kluby.load_clubs(), [])
    assert document["radny"] == kluby.GROUP_AUTHOR
    assert document["kluby"] == ["KO"]


def test_unknown_club_is_inne():
    document = {"radny": "Ktoś Nowy", "klub": "", "data": "2025-01-01"}
    kluby.assign(document, kluby.load_clubs(), kluby.load_radni())
    assert document["kluby"] == ["inne"]


def test_iso_date():
    assert kluby.iso_date("13.06.2024") == "2024-06-13"
    assert kluby.iso_date("2024-06-13 10:00") == "2024-06-13"
    assert kluby.iso_date("") is None


DETAIL = """
<article class="bip-article">
 <div class="bip-article-data-tile"><dt>Interpelacja/zapytanie</dt><dd>Interpelacja</dd></div>
 <div class="bip-article-data-tile"><dt>Numer</dt><dd>2301</dd></div>
 <div class="bip-article-data-tile"><dt>Radny</dt><dd>Zabłocki Wojciech</dd></div>
 <div class="bip-article-data-tile"><dt>Klub</dt><dd>Klub Prawo i Sprawiedliwość</dd></div>
 <div class="bip-article-data-tile"><dt>Odpowiedź</dt><dd>Udzielono</dd></div>
 <div class="sublist-container"><h3>Interpelacja/zapytanie</h3><a href="/documents/1/pismo.pdf">pismo.pdf</a></div>
 <div class="sublist-container"><h3>Odpowiedź</h3><a href="/documents/1/odp.pdf">odp.pdf</a></div>
</article>
"""


def test_parse_detail_separates_letter_and_answer():
    fields = parse.parse_detail(DETAIL, "https://bip.warszawa.pl/web/rada-warszawy/-/x")
    assert fields["pdf_pismo_url"].endswith("pismo.pdf")
    assert fields["pdf_odpowiedz_url"].endswith("odp.pdf")
    assert fields["status"] == "udzielono"
    assert fields["numer"] == 2301


def _row(href, numer, data):
    return ('<li class="search-entry-list-item bip-interpelacja-zapytanie-list-item">'
            '<a class="search-entry-link-wrapper" href="%s"><dl>'
            '<div class="search-entry-data-row"><dt><p class="search-entry-data-label">Numer</p></dt>'
            '<dd><p>%s</p></dd></div>'
            '<div class="search-entry-data-row"><dt><p class="search-entry-data-label">Data</p></dt>'
            '<dd><p>%s</p></dd></div></dl></a></li>' % (href, numer, data))


def test_list_page_uses_number_field_not_broken_slug():
    html = "Pokaż wyniki (2339)" + "".join([
        _row("/web/rada-warszawy/-/zablocki-wojciech-interpelacja-nr-2301", "2301", "2026-11-26"),
        # zepsuty adres w BIP: numer tylko z pola "Numer"
        _row("/web/rada-warszawy/-/kowalczyk-damian-interpelacjakowalczyk-damian-interpelacja-nr-1319-nr-1317-duplikuj-1",
             "1319", "2025-09-01"),
        _row("/web/rada-warszawy/-/-uczak-melania-zapytanie-nr-1299", "1299", "2025-08-20"),
    ])
    total, documents = fetch.parse_list_page(html)
    assert total == 2339
    assert [d["id"] for d in documents] == ["interpelacja-2301", "interpelacja-1319", "zapytanie-1299"]
    assert documents[0]["data_listy"] == "2026-11-26"


def test_stitch_rings():
    rings = gazetteer._stitch_rings([[[0, 0], [1, 0]], [[1, 1], [1, 0]], [[1, 1], [0, 1], [0, 0]]])
    assert len(rings) == 1 and rings[0][0] == rings[0][-1] and len(rings[0]) == 5


def test_letter_named_after_surname_ending_in_a_is_not_an_answer():
    html = """<article class="bip-article">
     <div class="bip-article-data-tile"><dt>Odpowiedź</dt><dd>Nie udzielono</dd></div>
     <div class="sublist-container"><h3>Interpelacja/zapytanie</h3>
       <a href="/documents/1/2292_int_26_11_2026_Borowska.pdf">2292_int_26_11_2026_Borowska.pdf</a></div>
    </article>"""
    fields = parse.parse_detail(html, "https://bip.warszawa.pl/web/rada-warszawy/-/x")
    assert fields["pdf_pismo_url"].endswith("Borowska.pdf")
    assert fields["pdf_odpowiedz_url"] is None


def _detail(answer_files):
    links = "".join('<a href="/documents/1/2/%s/uuid?t=1">Pobierz</a>' % name for name in answer_files)
    return ("""<article class="bip-article">
     <div class="bip-article-data-tile"><dt>Odpowiedź</dt><dd>Udzielono</dd></div>
     <div class="sublist-container"><h3>Interpelacja/zapytanie</h3>
       <a href="/documents/1/2/2214_int_28_10_2026_Zablocki.pdf/uuid?t=1">Pobierz</a></div>
     <div class="sublist-container"><h3>Odpowiedź</h3>%s</div></article>""" % links)


def test_deadline_extension_is_not_an_answer():
    fields = parse.parse_detail(_detail(["2214_przed_16_11_2026_Zablocki.pdf",
                                         "2214_przed_16_11_2026_Zablocki_wersja_tekstowa.docx"]), "https://x/")
    assert fields["status"] == "przedluzono"
    assert fields["pdf_odpowiedz_url"] is None and fields["pdf_przedluzenie_url"]
    assert fields["pdf_pismo_nazwa"] == "2214_int_28_10_2026_Zablocki.pdf"


def test_real_answer_wins_and_text_version_is_found():
    fields = parse.parse_detail(_detail(["2214_przed_16_11_2026_Zablocki.pdf", "2214_odp_30_11_2026_Zablocki.pdf",
                                         "2214_odp_30_11_2026_Zablocki_wersja_tekstowa.docx"]), "https://x/")
    assert fields["status"] == "udzielono"
    assert fields["pdf_odpowiedz_nazwa"] == "2214_odp_30_11_2026_Zablocki.pdf"
    assert fields["docx_odpowiedz_url"].endswith("Zablocki_wersja_tekstowa.docx/uuid?t=1")

def test_split_names_strips_club_in_parentheses():
    # BIP dopisuje klub do nazwiska: "Mazurek Piotr (pis)"
    assert kluby.split_names("Mazurek Piotr (pis)") == ["Mazurek Piotr"]
    assert kluby.split_names("Kowalczyk Damian, Zabłocki Wojciech (PiS)") == ["Kowalczyk Damian", "Zabłocki Wojciech"]


def test_canonical_name_maps_bip_typo_via_aliases():
    cfg = [{"nazwa": "Beata Michalak", "aliasy": ["Beata Michalec"]}]
    assert kluby.canonical_name("Michalec Beata", cfg) == "Beata Michalak"
    assert kluby.canonical_name("Beata Michalak", cfg) == "Beata Michalak"
    assert kluby.canonical_name("Kowalczyk Damian", cfg) == "Kowalczyk Damian"


def test_assign_uses_canonical_names():
    doc = {"radny": "Michalec Beata", "klub": "Klub Koalicja Obywatelska", "data": "2026-06-25"}
    kluby.assign(doc, kluby.load_clubs(), kluby.load_radni())
    assert doc["radni"] == ["Beata Michalak"]
    doc2 = {"radny": "Mazurek Piotr (pis)", "klub": "Klub Prawo i Sprawiedliwość", "data": "2026-08-25"}
    kluby.assign(doc2, kluby.load_clubs(), kluby.load_radni())
    assert doc2["radni"] == ["Mazurek Piotr"]
