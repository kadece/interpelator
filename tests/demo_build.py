"""Podgląd mapy na danych SYNTETYCZNYCH (bez sieci): python -m tests.demo_build /tmp/demo

Granica i ulice są umowne (kwadrat), dokumenty wymyślone - tylko do sprawdzenia wyglądu.
"""
import random
import sys
from pathlib import Path

from pipeline import build, config, geo, kluby
from tests.conftest import FAKE

TOPICS = [
    ("progu zwalniającego na ulicy Henryka Brodatego, w pobliżu numeru 55", "Radny wnioskuje o próg zwalniający.",
     "Zarząd przekazał wniosek do ZDM."),
    ("przejścia dla pieszych na skrzyżowaniu ulic Brodatego i Regulskiej", "Radna pyta o termin wyznaczenia przejścia.", None),
    ("remontu chodnika na ul. Regulskiej", "Radny pyta o harmonogram remontu chodnika.", "Remont zaplanowano na 2026 r."),
    ("ekranów akustycznych przy ul. Połczyńskiej", "Radny pyta o budowę ekranów.", "Sprawa w kompetencji GDDKiA."),
    ("ruchu jednokierunkowego na ul. Posag 7 Panien", "Radny pyta o zmianę organizacji ruchu.", "Termin: wrzesień 2024."),
    ("projektu budżetu dzielnicy na 2025 rok", "Radna pyta o podział środków.", "Zarząd przedstawił harmonogram."),
    ("oświetlenia przy ul. Regulskiej 10", "Radny wnioskuje o dodatkową latarnię.", None),
    ("koszy na śmieci przy ul. Gierdziejewskiego", "Radny wnioskuje o dostawienie koszy.", "Kosze ustawiono."),
]


def main(target: str) -> None:
    out = Path(target)
    config.SITE_DIR = out
    config.MAP_DIR = out / "mapa"
    gaz = geo.Gazetteer(FAKE, {"pomijaj": [{"ulica": "Plac Czerwca 1976 r.", "numer": "1"}]})
    random.seed(4)
    # nazwiska celowo zmyślone - dane demo nie mogą udawać prawdziwych pism
    radni = {"BiZU": ["Radna Przykładowa A", "Radny Przykładowy B"], "KO": ["Radna Przykładowa C", "Radny Przykładowy D"],
             "PiS": ["Radny Przykładowy E", "Radna Przykładowa F"], "SOwU": ["Radny Przykładowy G", "Radna Przykładowa H"]}
    clubs_cfg = kluby.load_clubs()
    documents = []
    for number in range(1, 61):
        club = random.choice(list(radni))
        temat, pyt, odp = random.choice(TOPICS)
        typ = random.choice(["interpelacja", "interpelacja", "zapytanie", "wniosek"])
        names = [random.choice(radni[club])]
        if number % 17 == 0:
            names.append(radni["SOwU"][0] if club != "SOwU" else radni["KO"][0])
        document = {
            "id": "%s-%d" % (typ, number), "typ": typ, "numer": number,
            "data": "2025-%02d-%02d" % (random.randint(1, 12), random.randint(1, 28)),
            "radny": ", ".join(names), "klub": "", "temat": temat, "status": "udzielono" if odp else "nie udzielono",
            "podsumowanie_pismo": pyt, "podsumowanie_odpowiedz": odp or "",
            "url_bip": "https://bip.warszawa.pl/web/ursus/interpelacje-zapytania-szukaj", "updated": "2026-11-28",
        }
        document["klub"] = ", ".join([club] + (["SOwU" if club != "SOwU" else "KO"] if len(names) > 1 else []))
        kluby.assign(document, clubs_cfg, [])
        geo.locate(document, gaz, use_llm=False)
        documents.append(document)
    build.build_site(documents, [], clubs_cfg, FAKE)
    print("Zbudowano %d dokumentow w %s (na mapie: %d)" % (
        len(documents), out, sum(1 for d in documents if d["lokalizacje"])))


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "/tmp/demo")
