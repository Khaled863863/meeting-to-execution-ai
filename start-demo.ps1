<#
  start-demo.ps1 - one-command local demo on Windows (no Docker, no Ollama, no API keys).

  Uses: SQLite, the deterministic analyzer (no LLM), hashing embeddings, simulated HR/Jira/Slack.

  Run from the repository root:
      powershell -ExecutionPolicy Bypass -File .\start-demo.ps1
  Options:
      -KeepData   keep the existing demo database (default: reset to fresh fictional seed data)
      -Rebuild    force a fresh frontend production build
      -WithOllama use a local Ollama model for analysis if one is running (free, offline, data stays on
                  this laptop). Setup once: install Ollama from ollama.com, then run  ollama pull qwen2.5:3b
                  If no model is found, the demo falls back to the deterministic analyzer and says so.
      -WithApi    use a hosted model (for example a free Google Gemini or Groq key) for the fictional demo
                  data. Setup once: copy .env.example to backend\.env and set EXTERNAL_LLM_PRESET and
                  EXTERNAL_LLM_API_KEY there. The key stays in that file (never committed). Combined with
                  -WithOllama, the local model is tried first.
  Requires: Python 3.11-3.13 and Node.js 20+ on PATH.
#>
param([switch]$KeepData, [switch]$Rebuild, [switch]$WithOllama, [switch]$WithApi)

$ErrorActionPreference = "Stop"
$Root     = $PSScriptRoot
$Backend  = Join-Path $Root "backend"
$Frontend = Join-Path $Root "frontend"
$Venv     = Join-Path $Backend ".venv"
$VenvPy   = Join-Path $Venv "Scripts\python.exe"
$BackendUrl = "http://127.0.0.1:8000"   # 127.0.0.1, not localhost: avoids IPv6 (::1) mismatches on Windows

function Step($msg) { Write-Host "`n==> $msg" -ForegroundColor Cyan }
function Fail($msg) { Write-Host "ERROR: $msg" -ForegroundColor Red; exit 1 }
function Check-Exit($what) { if ($LASTEXITCODE -ne 0) { Fail "$what failed (exit code $LASTEXITCODE)" } }

function Port-InUse($port) {
    $c = Get-NetTCPConnection -LocalPort $port -State Listen -ErrorAction SilentlyContinue
    return [bool]$c
}

function Wait-Url($url, $seconds) {
    $deadline = (Get-Date).AddSeconds($seconds)
    while ((Get-Date) -lt $deadline) {
        try {
            $r = Invoke-WebRequest -Uri $url -UseBasicParsing -TimeoutSec 3
            if ($r.StatusCode -lt 500) { return $true }
        } catch { Start-Sleep -Seconds 1 }
    }
    return $false
}

# ---------------------------------------------------------------- prerequisites
Step "Checking prerequisites"
$ErrorActionPreference = "Continue"   # probes below may write to stderr; must not abort (Windows PowerShell 5.1)
$PyCmd = $null; $PyArgs = @()
foreach ($v in @("3.12", "3.13", "3.11")) {
    if (Get-Command py -ErrorAction SilentlyContinue) {
        & py "-$v" -c "import sys" 2>$null
        if ($LASTEXITCODE -eq 0) { $PyCmd = "py"; $PyArgs = @("-$v"); break }
    }
}
if (-not $PyCmd -and (Get-Command python -ErrorAction SilentlyContinue)) {
    $ver = & python -c "import sys; print('%d.%d' % sys.version_info[:2])" 2>$null
    if ($LASTEXITCODE -eq 0 -and $ver -match '^3\.(1[1-9])$') { $PyCmd = "python" }
}
$ErrorActionPreference = "Stop"
if (-not $PyCmd) { Fail "Python 3.11+ not found. Install Python 3.12 from python.org (tick 'Add to PATH')." }
Write-Host "Python: $PyCmd $PyArgs"

if (-not (Get-Command node -ErrorAction SilentlyContinue)) { Fail "Node.js not found. Install Node.js 20 LTS or newer from nodejs.org." }
$nodeMajor = [int]((& node --version).TrimStart("v").Split(".")[0])
if ($nodeMajor -lt 20) { Fail "Node.js $(& node --version) is too old; install Node.js 20 LTS or newer." }
Write-Host "Node:   $(& node --version)"

foreach ($p in 8000, 3000) {
    if (Port-InUse $p) { Fail "Port $p is already in use. Close the program using it (or a previous demo window) and re-run." }
}

# ---------------------------------------------------------------- demo environment (process-scoped only)
$env:ENVIRONMENT            = "development"
$env:LLM_PROVIDER           = "rule_based"   # deterministic analyzer (no LLM) - labelled as such in the UI
$env:EMBEDDING_PROVIDER     = "hashing"
$env:TRANSCRIPTION_PROVIDER = "disabled"
$env:INTEGRATION_MODE       = "demo"         # simulated HR / Jira / Slack, every record labelled simulated
$env:ALLOW_EXTERNAL_LLM     = "false"
$env:FRONTEND_ORIGIN        = "http://localhost:3000"
$env:PYTHONUTF8             = "1"            # Arabic text + UTF-8 files on Windows code pages
$env:PYTHONIOENCODING       = "utf-8"
$env:BACKEND_URL            = $BackendUrl
$env:NEXT_TELEMETRY_DISABLED = "1"

if ($WithOllama) {
    Step "Checking for a local Ollama model"
    $models = @()
    try {
        $tags = Invoke-RestMethod -Uri "http://127.0.0.1:11434/api/tags" -TimeoutSec 3
        $models = @($tags.models | ForEach-Object { $_.name })
    } catch { $models = @() }
    if ($models.Count -gt 0) {
        $env:LLM_PROVIDER        = "auto"   # Ollama first, deterministic analyzer if a call fails
        $env:OLLAMA_BASE_URL     = "http://127.0.0.1:11434"
        $env:LLM_TIMEOUT_SECONDS = "300"    # CPU laptops are slow; the fallback still covers a timeout
        if ($models -contains "qwen2.5:3b") { $env:OLLAMA_SMALL_MODEL = "qwen2.5:3b" } else { $env:OLLAMA_SMALL_MODEL = $models[0] }
        if (-not ($models -contains "qwen2.5:7b")) { $env:OLLAMA_LARGE_MODEL = $env:OLLAMA_SMALL_MODEL }
        Write-Host "Ollama found with: $($models -join ', '). Analysis will use $($env:OLLAMA_SMALL_MODEL)." -ForegroundColor Green
    } else {
        Write-Host "No Ollama model is running on port 11434, so the demo uses the deterministic analyzer (no LLM)." -ForegroundColor Yellow
        Write-Host "To enable it: install Ollama from ollama.com, run  ollama pull qwen2.5:3b  and start this script again with -WithOllama."
    }
}

if ($WithApi) {
    Step "Checking backend\.env for a hosted model key"
    $envFile = Join-Path $Backend ".env"
    $hasKey = $false; $hasTarget = $false
    if (Test-Path $envFile) {
        $hasKey    = [bool](Select-String -Path $envFile -Pattern '^\s*EXTERNAL_LLM_API_KEY\s*=\s*\S+' -Quiet)
        $hasTarget = [bool](Select-String -Path $envFile -Pattern '^\s*EXTERNAL_LLM_(PRESET|BASE_URL)\s*=\s*\S+' -Quiet)
    }
    if ($hasKey -and $hasTarget) {
        if ($env:LLM_PROVIDER -ne "auto") { $env:LLM_PROVIDER = "external" }  # with -WithOllama: local model first
        $env:ALLOW_EXTERNAL_LLM           = "true"
        $env:EXTERNAL_LLM_ALLOW_SENSITIVE = "true"   # the seeded meetings are fictional; never use with real data
        Write-Host "Hosted model enabled for the fictional demo data (key read from backend\.env, not shown)." -ForegroundColor Green
    } else {
        Write-Host "backend\.env has no EXTERNAL_LLM_API_KEY and EXTERNAL_LLM_PRESET, so the hosted model stays off." -ForegroundColor Yellow
        Write-Host "To enable it: copy .env.example to backend\.env, set EXTERNAL_LLM_PRESET=gemini and your key, then re-run with -WithApi."
    }
}

# ---------------------------------------------------------------- backend
Step "Backend: Python virtual environment + dependencies"
if (-not (Test-Path $VenvPy)) {
    & $PyCmd @PyArgs -m venv $Venv; Check-Exit "Creating the virtual environment"
}
& $VenvPy -m pip install --disable-pip-version-check -q --upgrade pip; Check-Exit "pip upgrade"
& $VenvPy -m pip install --disable-pip-version-check -q -r (Join-Path $Backend "requirements.txt"); Check-Exit "pip install"

Step "Backend: database migrations + fictional demo data (SQLite)"
Push-Location $Backend
try {
    if ($KeepData) { & $VenvPy -m app.seed } else { & $VenvPy -m app.seed --reset }
    Check-Exit "Database setup / seeding"
} finally { Pop-Location }

Step "Backend: starting on $BackendUrl (new window)"
Start-Process -FilePath $VenvPy -WorkingDirectory $Backend `
    -ArgumentList @("-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", "8000")
if (-not (Wait-Url "$BackendUrl/api/health" 90)) { Fail "Backend did not start - check its window for the error." }
Write-Host "Backend is up."
try {
    $health = Invoke-RestMethod -Uri "$BackendUrl/api/health" -TimeoutSec 5
    Write-Host "Meeting analysis will use: $($health.llm.active_for_meetings)"
} catch { }

# ---------------------------------------------------------------- frontend
Step "Frontend: installing packages"
Push-Location $Frontend
try {
    if (-not (Test-Path (Join-Path $Frontend "node_modules"))) {
        & npm.cmd ci --no-audit --no-fund; Check-Exit "npm ci"
    }
    if ($Rebuild -or -not (Test-Path (Join-Path $Frontend ".next\BUILD_ID"))) {
        Step "Frontend: production build (1-3 minutes, once)"
        & npm.cmd run build; Check-Exit "npm run build"
    }
} finally { Pop-Location }

Step "Frontend: starting on http://localhost:3000 (new window)"
Start-Process -FilePath "npm.cmd" -WorkingDirectory $Frontend -ArgumentList @("start")
if (-not (Wait-Url "http://localhost:3000/login" 90)) { Fail "Frontend did not start - check its window for the error." }

Start-Process "http://localhost:3000"

Write-Host ""
Write-Host "Demo is running:  http://localhost:3000" -ForegroundColor Green
Write-Host "Password for every account: demo1234"
Write-Host "  organizer@nahda.example  - creates and processes the meeting"
Write-Host "  layla@nahda.example      - Operations manager, approves the project"
Write-Host "  sara@nahda.example       - employee, updates task progress"
Write-Host "  admin@nahda.example      - org admin (cannot see the restricted meeting)"
Write-Host "Walkthrough: docs\demo-script.md.  To stop: close the two server windows."
