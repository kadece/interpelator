# Aktualizacja na Windows: BIP -> data/ -> docs/ -> git push (GitHub Pages publikuje sam).
# Odpowiednik scripts/update.sh dla Harmonogramu zadań (deploy/windows/).
#
# Użycie:  powershell -NoProfile -ExecutionPolicy Bypass -File scripts\update-windows.ps1 [-MaxProcess 60] [-NoPush]
# Log:     %LOCALAPPDATA%\interpelacje-warszawa\update.log
#
# -MaxProcess ogranicza płatny etap (OCR + model) do N pism na przebieg - zabezpieczenie
# kredytów Mistrala, gdyby coś poszło nie tak. Tygodniowo przybywa ok. 15-25 pism.
param(
    [int]$MaxProcess = 60,
    [switch]$NoPush,
    [string]$GitCmd = ""
)

$ErrorActionPreference = "Continue"
# Python pisze UTF-8 (PYTHONIOENCODING niżej) - bez tego log ma krzaki zamiast polskich znaków
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
$Repo = Split-Path -Parent $PSScriptRoot
Set-Location $Repo

$LogDir = Join-Path $env:LOCALAPPDATA "interpelacje-warszawa"
New-Item -ItemType Directory -Force $LogDir | Out-Null
$Log = Join-Path $LogDir "update.log"
if ((Test-Path $Log) -and (Get-Item $Log).Length -gt 2MB) {
    Move-Item $Log "$Log.1" -Force
}

function Write-Log([string]$Text) {
    $line = "{0}  {1}" -f (Get-Date -Format "yyyy-MM-dd HH:mm:ss"), $Text
    Add-Content -Path $Log -Value $line -Encoding UTF8
    Write-Host $line
}

function Invoke-Logged([string]$Exe, [string[]]$Arguments) {
    # stderr programów (git, python) idzie do logu; w PS 5.1 bez wyjątków NativeCommandError
    & $Exe @Arguments 2>&1 | ForEach-Object { Write-Log ("    " + "$_") }
    return $LASTEXITCODE
}

# --- blokada: dwa przebiegi naraz psułyby data/interpelacje.json
$LockPath = Join-Path $Repo ".update.lock"
try {
    $Lock = [System.IO.File]::Open($LockPath, "OpenOrCreate", "ReadWrite", "None")
} catch {
    Write-Log "Aktualizacja juz trwa - koncze."
    exit 0
}

$status = 1
try {
    Write-Log "== start (MaxProcess=$MaxProcess) =="

    # --- git: przenośny git (systemowy GCM potrafi zawisnąć); bez okien logowania w tle
    # @() - przy jednym trafieniu Where-Object zwraca napis, a [0] dałoby jego pierwszą literę
    $candidates = @(@($GitCmd, $env:INTERPELACJE_GIT_CMD, (Join-Path $HOME ".vibe\work\portable\git\cmd")) |
        Where-Object { $_ -and (Test-Path (Join-Path $_ "git.exe")) })
    if ($candidates) { $env:PATH = "$($candidates[0]);$env:PATH" }
    $env:GIT_TERMINAL_PROMPT = "0"
    $env:GCM_INTERACTIVE = "never"
    $Git = (Get-Command git -ErrorAction SilentlyContinue).Source
    if (-not $Git) { throw "Nie znaleziono gita" }

    $Py = Join-Path $Repo ".venv\Scripts\python.exe"
    if (-not (Test-Path $Py)) { throw "Brak .venv - utworz: python -m venv .venv; .venv\Scripts\pip install -r pipeline\requirements.txt" }
    if (-not (Test-Path (Join-Path $Repo "secrets.env"))) { Write-Log "UWAGA: brak secrets.env - przebieg bez Mistrala (tylko slowniki)" }

    if ((Invoke-Logged $Git @("pull", "--rebase", "--autostash", "-q")) -ne 0) { throw "git pull nie powiodl sie" }

    $env:PYTHONIOENCODING = "utf-8"
    $env:PYTHONUNBUFFERED = "1"
    # platny etap tylko dla pism z ostatnich 60 dni; starsze lata idą trybem wsadowym (pipeline.wsad)
    $code = Invoke-Logged $Py @("-m", "pipeline.run", "--max-process", "$MaxProcess", "--nowsze-niz-dni", "60")
    if ($code -ne 0) { throw "pipeline.run zakonczyl sie kodem $code (stan zapisany - kolejny przebieg dokonczy)" }

    Invoke-Logged $Git @("add", "data", "docs") | Out-Null
    & $Git diff --cached --quiet
    if ($LASTEXITCODE -eq 0) {
        Write-Log "Brak zmian do opublikowania."
    } else {
        if ((Invoke-Logged $Git @("commit", "-q", "-m", "dane: aktualizacja $(Get-Date -Format yyyy-MM-dd)")) -ne 0) { throw "git commit nie powiodl sie" }
        if ($NoPush) {
            Write-Log "Commit zrobiony, push pominiety (-NoPush)."
        } else {
            $pushed = (Invoke-Logged $Git @("push", "-q")) -eq 0
            if (-not $pushed) {
                Write-Log "push nie przeszedl - ponawiam po pull --rebase"
                Invoke-Logged $Git @("pull", "--rebase", "-q") | Out-Null
                $pushed = (Invoke-Logged $Git @("push", "-q")) -eq 0
            }
            if (-not $pushed) { throw "git push nie powiodl sie (poswiadczenia GitHuba?)" }
            Write-Log ("Opublikowano: " + (& $Git log -1 --format=%h))
        }
    }
    $status = 0
} catch {
    Write-Log ("BLAD: " + $_.Exception.Message)
} finally {
    Write-Log "== koniec, status: $status =="
    $Lock.Close()
}
exit $status
