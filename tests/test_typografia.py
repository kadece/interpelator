from pipeline import typografia

N = typografia.NBSP


def test_sieroty_i_skroty():
    assert typografia.text("budowa i w Ursusie") == f"budowa i{N}w{N}Ursusie"
    assert typografia.text("interpelacja nr 12 ul. Posag 7 Panien") == f"interpelacja nr{N}12 ul.{N}Posag 7 Panien"
    assert typografia.text("Plac Czerwca 1976 r.") == f"Plac Czerwca 1976{N}r."
    # słowa kończące się na literę z listy nie są ruszane
    assert typografia.text("droga dojazdowa do szkoły") == "droga dojazdowa do szkoły"


def test_wdowy_tylko_w_blokach():
    out = typografia.html("<p>Prośba o naprawę chodnika przy szkole</p><td>jedna dwie trzy cztery</td>")
    assert f"przy{N}szkole</p>" in out
    assert "trzy cztery</td>" in out


def test_nie_rusza_atrybutow_ani_skryptow():
    src = '<a title="a b c d" href="x">Mapa i lista</a><script>var a = "i w";</script><style>a b {}</style>'
    out = typografia.html(src)
    assert 'title="a b c d"' in out
    assert 'var a = "i w";' in out
    assert "a b {}" in out
    assert f"Mapa i{N}lista" in out
