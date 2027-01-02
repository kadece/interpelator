# Interpelacje Rady m.st. Warszawy na mapie

Nieoficjalny, automatycznie aktualizowany serwis z interpelacjami i zapytaniami radnych **Rady m.st. Warszawy, kadencja 2024–2029**. Każde pismo, które wskazuje miejsce, jest punktem na mapie. Kolor oznacza klub, kształt rodzaj pisma (koło: interpelacja, kwadrat: zapytanie). Okienko punktu pokazuje autora, datę, dzielnicę, kategorie, streszczenie pytania i odpowiedzi oraz link do BIP. Filtry: klub, dzielnica, kategoria, rodzaj, odpowiedź, radny, daty.

Silnik to kopia silnika mapy Rady Dzielnicy Ursus ([kadece/interpelacje-bizu](https://github.com/kadece/interpelacje-bizu)), przestawiona na całe miasto.

## Jedna mapa dla miasta i 18 rad dzielnic

Przełącznik nad filtrami zmienia źródło danych bez przeładowania mapy.
`#rada=all` pokazuje wszystkie rady dzielnic. Wybór z listy albo kliknięcie
obszaru otwiera konkretną radę (np. `#rada=ursus`). Stare adresy przekierowują
na odpowiedni widok. Miejskie filtry dzielnic dotyczą położenia lub treści
pisma, a w trybie dzielnic o przynależności decyduje rada publikująca pismo.

Pierścień pokazuje podział punktów między kluby. Punkt wspólnego pisma
dzieli się po równo między kluby. Liczniki filtrów i statystyki liczą pisma,
w tym pisma bez współrzędnych, raz dla każdego podpisanego klubu.

Pisma bez wskazanego miejsca grupujemy przy ratuszu właściwej rady dzielnicy,
również na mapie wszystkich 18 rad. Plac Bankowy jest zarezerwowany dla pism
Rady Warszawy. Punkty zbiorcze nie zwiększają liczby rozpoznanych lokalizacji.
Warstwę ratuszy można wyłączyć w przełączniku warstw mapy.

### Dane rad dzielnic

Wszystkie 18 rad dzielnic publikuje interpelacje na tym samym BIP-ie (Liferay)
pod `bip.warszawa.pl/web/<slug>/interpelacje-zapytania-szukaj` — ten sam silnik
wyszukiwarki i kategoria kadencji 2024–2029 co Rada m.st. Warszawy, więc
pipeline miasta działa na nich bez zmian (lista slugów: `config/dzielnice.yml`).
Dane trzymane są osobno od miasta: `data/dzielnice/<slug>.json`.
Uwaga na id: to slug z adresu BIP, bo numeracja pism w dzielnicach bywa
restartowana w trakcie kadencji (wtedy „typ-numer” koliduje między latami).
Zbieranie idzie oknami dat (miesiące + automatyczne dzielenie przy luce), bo
stronicowanie wyszukiwarki BIP po samej dacie gubi pisma przy masowych publikacjach.

```powershell
python -m pipeline.dzielnice meta                      # metadane z list BIP (darmowe, inkrementalne)
python -m pipeline.dzielnice meta --dzielnica ursus    # jedna dzielnica
python -m pipeline.dzielnice plan                      # ile pism czeka na OCR
python -m pipeline.dzielnice process --max-process 50  # lokalnie, bez API: DOCX / Tesseract → słownik miejsc
python -m pipeline.dzielnice build                     # przebudowa stron dzielnic w docs/
```

Domyślnie `process` oraz `scripts/update-dzielnice.ps1` działają lokalnie nawet
z kluczem API. Potrzebne są Poppler (`pdftoppm` w PATH), Tesseract w PATH
lub standardowym katalogu Program Files i język `pol` (`tesseract --list-langs`).
Połączenie z BIP jest potrzebne do pobrania nowych pism. Przykład dla Ursusa:

```bash
python -m pipeline.dzielnice plan
python -m pipeline.dzielnice process --dzielnica ursus --max-process 50
python -m pipeline.dzielnice build
```

Powtórzenie komendy bierze kolejną partię. Zapis po każdym piśmie.
Błędy pobrania wracają na koniec kolejki. Odczyt najpierw próbuje DOCX,
potem polskiego OCR. Słownik OSM jest opcjonalny dla lokalnych punktów.
Słabe odczyty (krótki tekst lub mało długich słów w treści) trafiają osobno
do `ocr_review` lub `ocr_odpowiedz_review`. To heurystyka, która może też
oznaczyć druk. Surowy słaby tekst nie trafia do bazy.

Dopiero po przywróceniu API można osobno uruchomić płatne etapy:

```bash
python -m pipeline.dzielnice process --mode review --dzielnica ursus --max-process 5
python -m pipeline.dzielnice process --mode enrich --dzielnica ursus --max-process 5
```

`review` wymaga MISTRAL_API_KEY i wysyła tylko oznaczone PDF-y.
`enrich` korzysta ze skonfigurowanego modelu do brakujących streszczeń
i lokalizacji, bez ponownego OCR. Obie komendy wymagają jawnego limitu
pism. Jedno pismo może mieć dwa wielostronicowe PDF-y i wymagać dwóch
zapytań do modelu. Po zmianach ponów `build`. Tryb Rady Warszawy bez zmian.

### Sprawdzenie skanów przed próbą

`python -m pipeline.mistral_trial --prepare-scans` sprawdza PDF-y ze słabym
odczytem w aktualnym planie. Można podać `--limit` i `--review-limit`.
Polecenie nie wczytuje klucza, nie kontaktuje się z Mistralem i nie zmienia
raportu. Pliki trafiają wyłącznie do ignorowanego przez Git katalogu
`pipeline/cache/review`. Kopie są dostępne tylko tam, gdzie pobrano pliki.
Po wymianie skanu w BIP pod tym samym URL usuń jego lokalną kopię.

Próba sprawdza początek i koniec plików przed pierwszym płatnym żądaniem.
Identyczne pliki współautorów wysyła do OCR raz w obrębie próby. PDF-y nazwane
zdjęciem lub załącznikiem wymagają sprawdzenia, jeśli nie ma pisma głównego.
Błąd pobrania przerywa przygotowanie. Samo sprawdzenie pliku nie potwierdza
czytelności rękopisu.

Strony dzielnic przebudowuje też
zwykły `python -m pipeline.run --build-only` (build miasta wywołuje build dzielnic).

Dane pochodzą w całości z [BIP m.st. Warszawy](https://bip.warszawa.pl/web/rada-warszawy/interpelacje-zapytania-rada-warszawy). Mapa korzysta z danych © autorów OpenStreetMap (ODbL).

## Rada Warszawy od początku kadencji

BIP jest filtrowany po kadencji 2024–2029 i dacie od 1 maja 2024.
Automat Windows pobiera metadane raz, a następnie przetwarza lokalnie
kolejne partie po 250 pism. Po wyczerpaniu kolejki lub po pięciu godzinach
od startu Pythona kończy bieżące pismo i przechodzi do budowy strony
i publikacji. Błędy pobierania czekają na następne uruchomienie.
Jawny parametr PowerShell `-MaxProcess 250` ogranicza pracę do jednej partii.
Przebieg uruchomiony przed pobraniem tej wersji skryptu zachowuje stary limit.
Pobieranie zapisuje postęp co 50 szczegółów, a OCR co 10 pism.
Wymagania lokalne są takie jak dla dzielnic. W Windows skrypt sprawdza
też katalog Popplera w lokalnym środowisku Codex.

```bash
python -m pipeline.run --plan
python -m pipeline.run --max-process 250
python -m pipeline.run --drain-local
```

Powtórne uruchomienie omija gotowe załączniki oraz słabe skany
oznaczone do weryfikacji. Po odnowieniu limitu Mistrala można uruchomić
`python -m pipeline.run --mode review --max-process 5` wyłącznie dla tych
skanów. Limit dotyczy pism, każde może mieć także odpowiedź.
Dawny płatny tryb OCR i modelu wymaga jawnego `--mode api --max-process N`.
Filtr `--nowsze-niz-dni` dotyczy tego trybu.

Moduł `pipeline/wsad.py` (tryb wsadowy Mistrala, o połowę taniej) jest gotowy, ale **nieużywany**: wymaga włączenia płatności kartą w konsoli Mistrala, a projekt korzysta wyłącznie z kredytów z abonamentu.
## Jak to działa

```
BIP (lista z filtrem kadencji, od daty z zakres.yml) → strony szczegółów (metadane + PDF) → klub (pole „Klub” z BIP)
  → DOCX lub Tesseract → kategorie → miejsca → streszczenia → docs/ (mapa) → git push → GitHub Pages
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

## Harmonogram OCR

Rada Warszawy obejmuje całą kadencję przy każdym przebiegu tygodniowym.
Poniższy orientacyjny podział dotyczy lokalnej kolejki dzielnic.

| Okres | Zakres | Jak |
|---|---|---|
| I–VII 2027 | dzielnice 2026 (5226 pism) | co miesiąc `python -m pipeline.dzielnice process --since 2026-01-01 --do 2026-12-31 --max-process 750` |
| VIII 2027–II 2028 | dzielnice 2025 (4910 pism) | `process --since 2025-01-01 --do 2025-12-31 --max-process 750` |
| III–IX 2028 | dzielnice 2024 (4568 pism) | `process --since 2024-01-01 --do 2024-12-31 --max-process 750` |

Postęp co miesiąc: `python -m pipeline.dzielnice harmonogram --temp 850`.
Płatna weryfikacja słabszych skanów jest uruchamiana osobno.

**Wersja z OCR = mapa obowiązkowa.** Od pierwszej partii OCR strony dzielnic
dostają mapę (Leaflet) **obok listy** — nie zamiast niej. Punkty biorą się
z `geo.locate` (pole `lokalizacje` w `data/dzielnice/`), payload
`docs/dzielnice/<slug>/dane.json` już je przenosi (`pts`), a build dorzuci
`granica.geojson` dzielnicy z gazetteera (obszary MSI = granice dzielnic).
Implementacja mapy to osobny krok fazy OCR — przed publikacją pierwszych
punktów na żywo.

Partie miesięczne może odpalać zadanie Windows:
`deploy\windows\register-task-dzielnice.ps1` (skrypt `scripts\update-dzielnice.ps1`;
fazę ustawia się parametrami `-Since`/`-Do`/`-MaxProcess` zgodnie z tabelą wyżej).
Przenosiny automatu na inną maszynę: **`deploy\windows\MIGRACJA.md`**.

## Ujednolicenie klubów (dzielnice)

BIP zapisuje nazwy klubów rad dzielnic niechlujnie — warianty zapisu tego
samego klubu, literówki („Prawo I Sprawiedliwość", „Kolalicyjny") i zmiany
nazw w trakcie kadencji (np. Praga-Północ: „Porozumienie dla Pragi/Nowa
Lewica[/Lewica Razem][/Miasto Jest Nasze]" — ten sam klub, nazwa skracana
dwukrotnie). Mapowanie **dokładny zapis z BIP → nazwa kanoniczna** żyje w
`config/kluby-dzielnice.yml`; kanonikalizację robi `pipeline/kluby_dzielnice.py`
przy budowie strony (`_payload`), więc surowe dane w `data/dzielnice/*.json`
zostają nietknięte, a proces OCR zawsze operuje na surowych wartościach.
To osobny moduł od `pipeline/kluby.py` (kluby Rady m.st. Warszawy). Sekcja
`skroty:` tego pliku definiuje skróty klubów pokazywane przy radnych.

- Wpisy wieloklubowe („Klub A, Klub B") są dzielone po `", "` i mapowane
  częściami; wartość z przecinkiem wewnątrz nazwy ma wpis w całości.
- Puste pole klubu pokazuje się jako „Niezrzeszeni" (decyzja opiekuna).
- Świadomie NIEscalone wartości są w sekcji `pozostawione:` tego samego
  pliku — m.in. BiZU vs Stowarzyszenie Obywatelskie w Ursusie (osobne kluby),
  Razem dla Wawra vs Razem dla Wesołej (różne dzielnice), „Żoliborz Ma Głos!"
  (klub rozpadł się w VIII 2025 — zostaje jako historyczny), „Koalicyjny Klub
  Radnych" (Wesoła) i „Forum dla Rembertów" (opiekun nie wie — bez zmian).
- Raport scaleni i wartości do zmapowania: `python -m pipeline.kluby_dzielnice raport`.
  Test `test_pokrycie_wszystkich_wartosci_z_danych` wyłapuje nowe, nieznane
  warianty po każdym dobieraniu danych z BIP.

## Słownik radnych (dzielnice)

Pole „radny" w BIP dzielnic to **lista osób oddzielonych spacją** (bez
przecinków), z wariantami zapisu: kolejność imienia/nazwiska, myślniki,
podwójne imiona. Słownik `config/radni-dzielnice.yml` (nazwa kanoniczna
„Nazwisko Imię" + klub + aliasy) i parser `pipeline/radni_dzielnice.py`
(greedy: najpierw najrzadszy token) zamieniają surowy string na listę osób —
filtr radnego i statystyki działają **po osobie**, a przy nazwiskach widać
skróty klubów (sekcja `skroty:` w `config/kluby-dzielnice.yml`). Scalone
warianty tej samej osoby zweryfikowano m.in. w sieci (np. Wojciech Maciej
Chojnowski, Piotr Cezary Ślaski, Karolina Anna Mioduszewska). Raport:
`python -m pipeline.radni_dzielnice raport`; test
`test_cale_dane_parsuja_sie_bez_reszty` wyłapuje nowe osoby/warianty.
To osobny moduł od `pipeline/kluby.py` (radni Rady m.st. Warszawy).

## Uruchomienie (Windows)

```powershell
python -m venv .venv; .venv\Scripts\pip install -r pipeline\requirements.txt
.venv\Scripts\python -m pipeline.run --refresh-geo --no-llm --no-ocr   # słownik OSM + metadane z BIP (bez kosztów)
.venv\Scripts\python -m pipeline.run --plan                            # ile PDF-ów do OCR i pism do modelu
.venv\Scripts\python -m pipeline.run --max-process 100                 # lokalny OCR: najwyżej 100 pism (najnowsze najpierw)
.venv\Scripts\python -m pipeline.run --relocate --no-llm               # bez BIP i kosztów: przelicz punkty i stronę
.venv\Scripts\python -m pytest tests
```

`secrets.env` (poza gitem): `MISTRAL_API_KEY=...`.

Automat tygodniowy: `deploy\windows\register-task.ps1` rejestruje zadanie `Interpelacje-Warszawa-Update` (log: `%LOCALAPPDATA%\interpelacje-warszawa\update.log`).

## Własna domena (GitHub Pages)

Plan w [DOMENA.md](DOMENA.md).
