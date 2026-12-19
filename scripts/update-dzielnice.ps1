# Miesieczna aktualizacja rad dzielnic: BIP -> data/dzielnice/ -> partia OCR -> docs/ -> git push.
# Uruchamiana przez zadanie Harmonogramu (deploy\windows\register-task-dzielnice.ps1).
#
# Użycie: powershell -NoProfile -ExecutionPolicy Bypass -File scripts\update-dzielnice.ps1 `
#             [-MaxProcess 750] [-Since "2026-01-01"] [-Do "2026-12-31"] [-SkipMeta] [-NoPush]
# Log:     %LOCALAPPDATA%\interpelacje-warszawa\dzielnice.log
#
# -MaxProcess ogranicza platny etap (OCR + model) do N pism na przebieg - zabezpieczenie
# kredytow Mistrala. -Since/-Do wyznaczaja faze harmonogramu (README: "Harmonogram OCR") -
# na biezaca faze ustawia sie je przy rejestracji zadania lub w jego akcji.
# -SkipMeta pomija pelny pass metadanych (~1 h) - przydatne, gdy partia OCR idzie osobno.
param(
    [int]$MaxProcess = 750,
    [string]$Since = "",
    [string]$Do = "",
    [switch]$SkipMeta,
    [switch]$NoPush,
    [string]$GitCmd = ""
)

$ErrorActionPreference = "Continue"
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
$Repo = Split-Path -Parent $PSScriptRoot
Set-Location $Repo

$LogDir = Join-Path $env:LOCALAPPDATA "interpelacje-warszawa"
New-Item -ItemType Directory -Force $LogDir | Out-Null
$Log = Join-Path $LogDir "dzielnice.log"
if ((Test-Path $Log) -and (Get-Item $Log).Length -gt 2MB) {
    Move-Item $Log "$Log.1" -Force
}

function Write-Log([string]$Text) {
    $line = "{0}  {1}" -f (Get-Date -Format "yyyy-MM-dd HH:mm:ss"), $Text
    Add-Content -Path $Log -Value $line -Encoding UTF8
    Write-Host $line
}

function Invoke-Logged([string]$Exe, [string[]]$Arguments) {
    & $Exe @Arguments 2>&1 | ForEach-Object { Write-Log ("    " + "$_") }
    return $LASTEXITCODE
}

# --- blokada: dwa przebiegi naraz psułyby data/dzielnice/*.json
$LockPath = Join-Path $Repo ".update-dzielnice.lock"
try {
    $Lock = [System.IO.File]::Open($LockPath, "OpenOrCreate", "ReadWrite", "None")
} catch {
    Write-Log "Aktualizacja dzielnic juz trwa - koncze."
    exit 0
}

$status = 1
$paidFailed = $false
try {
    Write-Log "== start dzielnice (MaxProcess=$MaxProcess Since=$Since Do=$Do SkipMeta=$SkipMeta) =="

    # --- git: tak samo jak w update-windows.ps1 (param, env, przenosny, PATH)
    $candidates = @(@($GitCmd, $env:INTERPELACJE_GIT_CMD, (Join-Path $HOME ".vibe\work\portable\git\cmd")) |
        Where-Object { $_ -and (Test-Path (Join-Path $_ "git.exe")) })
    if ($candidates) { $env:PATH = "$($candidates[0]);$env:PATH" }
    $env:GIT_TERMINAL_PROMPT = "0"
    $env:GCM_INTERACTIVE = "never"
    $Git = (Get-Command git -ErrorAction SilentlyContinue).Source
    if (-not $Git) { throw "Nie znaleziono gita" }

    $Py = Join-Path $Repo ".venv\Scripts\python.exe"
    if (-not (Test-Path $Py)) { throw "Brak .venv - utworz: python -m venv .venv; .venv\Scripts\pip install -r pipeline\requirements.txt" }
    if (-not (Test-Path (Join-Path $Repo "secrets.env"))) { Write-Log "UWAGA: brak secrets.env - partia OCR bez Mistrala nie wystartuje" }

    if ((Invoke-Logged $Git @("pull", "--rebase", "--autostash", "-q")) -ne 0) { throw "git pull nie powiodl sie" }

    $env:PYTHONIOENCODING = "utf-8"
    $env:PYTHONUNBUFFERED = "1"

    if (-not $SkipMeta) {
        # pelny pass okienkowy po wszystkich 18 dzielnicach (~1 h): lapie nowe pisma
        # i zmiany statusow odpowiedzi w calym zakresie
        $code = Invoke-Logged $Py @("-m", "pipeline.dzielnice", "meta")
        if ($code -ne 0) { throw "pipeline.dzielnice meta zakonczyl sie kodem $code" }
    }

    $procArgs = @("-m", "pipeline.dzielnice", "process", "--max-process", "$MaxProcess")
    if ($Since) { $procArgs += @("--since", $Since) }
    if ($Do) { $procArgs += @("--do", $Do) }
    $code = Invoke-Logged $Py $procArgs
    if ($code -ne 0) {
        # Tryb do oporu: brak kredytow / blad platnego etapu nie moze blokowac publikacji.
        # Stan zapisuje sie per pismo, wiec kolejny przebieg dokona reszty.
        $paidFailed = $true
        Write-Log "UWAGA: etap platny przerwany (kod $code) - publikuje przetworzone pisma; kolejny przebieg dokona reszty"
    }

    $code = Invoke-Logged $Py @("-m", "pipeline.dzielnice", "build")
    if ($code -ne 0) { throw "pipeline.dzielnice build zakonczyl sie kodem $code" }

    Invoke-Logged $Git @("add", "data", "docs") | Out-Null
    & $Git diff --cached --quiet
    if ($LASTEXITCODE -eq 0) {
        Write-Log "Brak zmian do opublikowania."
    } else {
        if ((Invoke-Logged $Git @("commit", "-q", "-m", "dzielnice: aktualizacja $(Get-Date -Format yyyy-MM-dd)")) -ne 0) { throw "git commit nie powiodl sie" }
        if ($NoPush) {
            Write-Log "Commit zrobiony, push pominiety (-NoPush)."
        } else {
            $pushed = (Invoke-Logged $Git @("push", "-q")) -eq 0
            if (-not $pushed) {
                Write-Log "push nie przeszedl - ponawiam po pull --rebase"
                Invoke-Logged $Git @("pull", "--rebase", "-q") | Out-Null
                $pushed = (Invoke-Logged $Git @("push", "-q")) -eq 0
            }
            if (-not $pushed) { throw "git push nie przeszedl (poswiadczenia GitHuba?)" }
            Write-Log ("Opublikowano: " + (& $Git log -1 --format=%h))
        }
    }
    $status = 0
    if ($paidFailed) { $status = 2; Write-Log "status 2 = opublikowano, ale etap platny przerwany (np. brak kredytow)" }
} catch {
    Write-Log ("BLAD: " + $_.Exception.Message)
} finally {
    Write-Log "== koniec, status: $status =="
    $Lock.Close()
}
exit $status
