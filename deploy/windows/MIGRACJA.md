# Migracja automatu Windows na nową maszynę

Automat to dwa zadania Harmonogramu + skrypty w repo:

| Zadanie | Kiedy | Co robi | Skrypt | Log |
|---|---|---|---|---|
| `Interpelacje-Warszawa-Update` | co tydzień (pon 05:17) | miasto: nowe pisma z BIP → OCR/model (ostatnie 60 dni) → docs/ → push | `scripts\update-windows.ps1` | `%LOCALAPPDATA%\interpelacje-warszawa\update.log` |
| `Interpelacje-Dzielnice-Update` | co ~30 dni (domyślnie 1. dnia mies. 06:00) | dzielnice: metadane 18 rad → partia OCR (faza z README) → docs/ → push | `scripts\update-dzielnice.ps1` | `%LOCALAPPDATA%\interpelacje-warszawa\dzielnice.log` |

## Na nowej maszynie

1. **Git**: `winget install --id Git.Git -e` albo git przenośny + zmienna
   `INTERPELACJE_GIT_CMD` wskazująca katalog z `git.exe` (skrypty szukają też
   w `%USERPROFILE%\.vibe\work\portable\git\cmd` i na PATH).
   Przy pierwszym pushu zaloguj się do GitHuba (menedżer poświadczeń zapamięta).
2. **Python 3.12+**: `winget install Python.Python.3.12`.
3. **Klon repo**: `git clone https://github.com/kadece/interpelator.git C:\interpelator`
   — `data/` i `docs/` są w gicie, więc klon dostaje komplet (14 715 pism dzielnic
   i strony). Uwaga: kopia na thinkpadzie to ZIP bez `.git` — nie nadaje się na automat.
4. **Środowisko**:
   ```powershell
   cd C:\interpelator
   python -m venv .venv
   .venv\Scripts\pip install -r pipeline\requirements.txt
   ```
5. **Klucz Mistral**: utwórz `C:\interpelator\secrets.env` z linią `MISTRAL_API_KEY=...`
   — plik jest w `.gitignore`, więc **nie przychodzi z klonem**; przenieś go ręcznie
   ze starej maszyny (albo wygeneruj nowy klucz w console.mistral.ai).
6. **Zadania** (faza OCR = bieżący wiersz tabeli w README „Harmonogram OCR"):
   ```powershell
   powershell -ExecutionPolicy Bypass -File deploy\windows\register-task.ps1
   powershell -ExecutionPolicy Bypass -File deploy\windows\register-task-dzielnice.ps1 `
       -Since 2026-01-01 -Do 2026-12-31 -MaxProcess 750
   ```
   Przy zmianie fazy (kolejny rok) zarejestruj zadanie dzielnic ponownie z nowymi
   `-Since`/`-Do`.
7. **Test na sucho**, potem pełny przebieg:
   ```powershell
   powershell -File scripts\update-windows.ps1 -NoPush -MaxProcess 5
   powershell -File scripts\update-dzielnice.ps1 -NoPush -SkipMeta -MaxProcess 5
   ```
   Sprawdź logi, potem odpal bez `-NoPush`.

## Na starej maszynie

1. Najpierw upewnij się, że ostatni przebieg zakończył się push-em
   (w logu: `== koniec, status: 0 ==`).
2. Wyrejestruj zadania, żeby automat nie chodził w dwóch miejscach naraz:
   ```powershell
   Unregister-ScheduledTask -TaskName "Interpelacje-Warszawa-Update" -Confirm:$false
   Unregister-ScheduledTask -TaskName "Interpelacje-Dzielnice-Update" -Confirm:$false
   ```
3. Przenieś ręcznie `secrets.env` oraz ewentualne **niezapushowane** zmiany w `data/`
   (to, co jest w gicie, przejdzie przez klon samo).
4. Repo na starej maszynie można zostawić jako archiwum albo usunąć.

## Uwagi

- Blokady plików (`.update.lock`, `.update-dzielnice.lock`) chronią przed równoległymi
  przebiegami **na tej samej maszynie**. Dwie maszyny naraz mogą się nadpisywać w gicie —
  `git pull --rebase` przed pracą ogranicza ryzyko, ale jej nie eliminuje; dlatego stare
  zadania trzeba wyrejestrować.
- Miesięczne partie OCR dzielnic idą fazami z README („Harmonogram OCR"); parametry
  `-Since`/`-Do`/`-MaxProcess` w akcji zadania ustawiają bieżącą fazę.
- Wersja z OCR wymaga **mapy na stronach dzielnic** (obok listy) — patrz README,
  sekcja „Harmonogram OCR".
