# Interpelacje Rady m.st. Warszawy na mapie

Nieoficjalny, automatycznie aktualizowany serwis z interpelacjami i zapytaniami radnych **Rady m.st. Warszawy, kadencja 2024–2029**. Każde pismo, które wskazuje miejsce, jest punktem na mapie. Kolor oznacza klub, kształt rodzaj pisma (koło: interpelacja, kwadrat: zapytanie). Okienko punktu pokazuje autora, datę, dzielnicę, kategorie, streszczenie pytania i odpowiedzi oraz link do BIP. Filtry: klub, dzielnica, kategoria, rodzaj, odpowiedź, radny, daty.

Silnik to kopia silnika mapy Rady Dzielnicy Ursus ([kadece/interpelacje-bizu](https://github.com/kadece/interpelacje-bizu)), przestawiona na całe miasto.

Dane pochodzą w całości z [BIP m.st. Warszawy](https://bip.warszawa.pl/web/rada-warszawy/interpelacje-zapytania-rada-warszawy). Mapa korzysta z danych © autorów OpenStreetMap (ODbL).

## Zakres i przenoszenie lat poprzednich

Baza obejmuje pisma od daty z `config/zakres.yml` (pole `od`). Start: **rok 2026** (ok. 740 pism). Starsze lata kadencji dochodzą partiami, żeby rozłożyć koszt OCR:

| krok | `od` | pism (ok.) | koszt Mistrala (ok.) |
|---|---|---|---|
| 1 | `2026-01-01` | 748 | ok. 17 € (faktycznie, XII 2026) |
| 2 | `2025-07-01` | 450 | ok. 10 € |
| 3 | `2025-01-01` | 450 | ok. 10 € |
| 4 | `2024-05-01` | 650 | ok. 15 € |

Każdy krok idzie **trybem wsadowym** Mistrala (o połowę taniej, wyniki do doby później):

```powershell
.venv\Scripts\python -m pipeline.run --no-ocr --no-llm      # po zmianie `od`: metadane nowych pism z BIP (bez kosztów)
.venv\Scripts\python -m pipeline.wsad plan                  # bez kosztów: ile PDF-ów do OCR, ile pytań do modelu
.venv\Scripts\python -m pipeline.wsad wyslij --max 300      # paczka OCR (odpowiedzi .docx czytane od razu, za darmo)
.venv\Scripts\python -m pipeline.wsad odbierz               # po kilku godzinach: wyniki -> baza -> strona
.venv\Scripts\python -m pipeline.wsad wyslij --max 300      # paczka pytań do modelu (kategorie, miejsca, streszczenia)
.venv\Scripts\python -m pipeline.wsad odbierz
```

Tryb wsadowy wymaga włączonych płatności w konsoli Mistrala (Billing); na samych kredytach API zwraca HTTP 402. Automat tygodniowy płaci w trybie zwykłym tylko za pisma z ostatnich 60 dni (`--nowsze-niz-dni 60`) i pomija pisma z wysłanych paczek, więc nie zapłaci za starsze lata drugi raz.

## Jak to działa

```
BIP (lista z filtrem kadencji, od daty z zakres.yml) → strony szczegółów (metadane + PDF) → klub (pole „Klub” z BIP)
  → OCR skanów (Mistral OCR) → kategorie → miejsca → streszczenia → docs/ (mapa) → git push → GitHub Pages
```

| moduł | rola |
|---|---|
| `pipeline/fetch.py` | stronicowanie wyszukiwarki BIP (kadencja 2024–2029), numer i data z listy wyników |
| `pipeline/parse.py` | metadane i linki PDF ze stron szczegółów |
| `pipeline/kluby.py` | przypisanie pisma do klubu (`config/kluby.yml`, z rozróżnieniem klubów Lewicy) |
| `pipeline/ocr.py` | OCR: Mistral OCR albo lokalny tesseract (`OCR_PROVIDER`) |
| `pipeline/llm.py` | model językowy: Mistral API albo serwer zgodny z OpenAI |
| `pipeline/classify.py` | kategorie z treści OCR (model, zapasowo słownik `config/taxonomy.yml`) |
| `pipeline/gazetteer.py` | granica miasta, dzielnice, obszary MSI, ulice, adresy, obiekty z OSM → `data/geo/gazetteer.json.gz` |
| `pipeline/geo.py` | miejsca z treści pisma → punkty na mapie, dzielnice |
| `pipeline/summarize.py` | neutralne streszczenia pisma i odpowiedzi (1–2 zdania) |
| `pipeline/build.py` | strona statyczna w `docs/` (Jinja2, vanilla JS, Leaflet), `docs/CNAME` z `config/strona.yml` |

### Zasady umieszczania na mapie

- Miejsce wskazuje model językowy (adres, skrzyżowanie, ulica, obiekt, osiedle albo cała dzielnica).
- **Adres** trafia w punkt adresowy z OSM; brak numeru w OSM → najbliższy numer tej samej parzystości (do ±6).
- **Sama ulica** → punkt w połowie jej długości, na osi jezdni. Dzielnice: te, przez które biegnie co najmniej 25% ulicy.
- **Skrzyżowanie** → przecięcie osi obu ulic. **Obiekt** → współrzędne z OSM albo z `config/miejsca.yml`.
- **Osiedle / obszar MSI** (Gocław, Tarchomin…) → punkt orientacyjny, tylko gdy nie ma nic dokładniejszego.
- **Cała dzielnica** → bez punktu; pismo trafia do filtra tej dzielnicy, a na mapie do znacznika zbiorczego przy pl. Bankowym.
- Pisma o całym mieście (budżet, uchwały, spółki) nie mają miejsca i są w znaczniku zbiorczym.

Po każdym przebiegu `data/do_sprawdzenia.md` zawiera pisma z nierozpoznanym miejscem. Poprawki: `overrides.yml` albo `config/miejsca.yml`.

## Uruchomienie (Windows)

```powershell
python -m venv .venv; .venv\Scripts\pip install -r pipeline\requirements.txt
.venv\Scripts\python -m pipeline.run --refresh-geo --no-llm --no-ocr   # słownik OSM + metadane z BIP (bez kosztów)
.venv\Scripts\python -m pipeline.run --plan                            # ile PDF-ów do OCR i pism do modelu
.venv\Scripts\python -m pipeline.run --max-process 100                 # partia płatna: najwyżej 100 pism (najnowsze najpierw)
.venv\Scripts\python -m pipeline.run --relocate --no-llm               # bez BIP i kosztów: przelicz punkty i stronę
.venv\Scripts\python -m pytest tests
```

`secrets.env` (poza gitem): `MISTRAL_API_KEY=...`.

Automat tygodniowy: `deploy\windows\register-task.ps1` rejestruje zadanie `Interpelacje-Warszawa-Update` (log: `%LOCALAPPDATA%\interpelacje-warszawa\update.log`).

## Własna domena (GitHub Pages)

Plan w [DOMENA.md](DOMENA.md).
