# Próba Mistrala w GitHub Actions

Workflow **Interpelator - proba Mistrala** nie ma harmonogramu. Można uruchomić go ręcznie w Actions. Dodatkowy
jednorazowy wyzwalacz jest ograniczony do znacznika
`reports/start-mistral-trial-2027-01.json` na gałęzi
`codex/start-mistral-trial-2027-01-1000` zapisanego przez właściciela
`kadece` po pomiarze limitu.
W ustawieniach repozytorium należy skonfigurować sekret Actions
`MISTRAL_API_KEY`. Nie należy wprowadzać klucza ani danych rozliczeniowych
do pliku, polecenia, logu czy publicznego opisu uruchomienia.

## Przebieg

1. W Actions wybrać `plan` (domyślny), by policzyć kolejkę, sprawdzić
   zależności i klucz przez GET /models. Plan nie używa OCR ani czatu.
2. W panelu Mistrala sprawdzić i zapisać stan kredytów oraz limitu
   poza repozytorium. Sam poprawny GET /models nie potwierdza dostępnego limitu.
3. Wybrać raz `trial` z potwierdzeniem pomiaru. Domyślna partia obejmuje
   maksymalnie 1000 różnych pism, w tym maksymalnie 20 oznaczonych
   do weryfikacji OCR (łącznie, nie dodatkowo).
   Preferowane są najnowsze pisma z Tesseracta bez streszczenia.
4. Próba zapisuje dane i raport na `trial/mistral-2027-01-1000`.
   Rozpoczęcie drugiej płatnej próby zostanie zablokowane przez istnienie gałęzi.
   Błąd HTTP Mistrala, również 429, przerywa przetwarzanie. Nie ma ponawiania
   żądań po błędzie API.
5. Odczytać `reports/mistral-trial.json`: faktycznie wywołane dokumenty,
   wyniki przed i po, tokeny wejściowe/wyjściowe/cache według modelu,
   strony OCR. Raport nie zawiera wartości konta ani klucza.
   Sprawdzić stan kredytów w panelu po zakończeniu.
   Sprawdzić lokalizacje, w szczególności w Ursusie, a dopiero potem
   przeglądnąć i scalić gałąź wyników z main. Nie usuwać gałęzi próby przed
   zakończeniem testu. Zwykła lokalna aktualizacja miasta może działać oddzielnie,
   lecz przed scaleniem koniecznie sprawdzić konflikty plików danych.

Workflow nie ponawia gotowego OCR ani ręcznie ustawionych lokalizacji.
Kategoryzacja dzielnicowa nie jest obsługiwana przez bieżący pipeline;
próba nie wprowadza nowego schematu danych dla dzielnic.
Przetwarzanie lokalne (Tesseract) pozostaje niezależne.
Docelowy cotygodniowy proces pobierania nowych pism i analizy zostanie
dodany po zakończeniu uzupełniania bazy i akceptacji kosztów.
