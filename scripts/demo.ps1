<#
.SYNOPSIS
  Start Intent Router for a live demo.

.DESCRIPTION
  1. Checks Ollama is running (starts the Ollama app if it is installed but not running)
     and that the model is pulled.
  2. Warms the model up with one real classification call (loads it into RAM and primes
     the prompt cache).
  3. Starts the server in the background (PID saved to .cache\demo-server.pid,
     logs in .cache\server.log).
  4. Opens http://localhost:8000 and http://localhost:8000/review in the browser and copies
     the user API key to the clipboard (keys are never printed).

  Stop everything with:  scripts\demo_stop.ps1

.PARAMETER Model
  Ollama model for this session only (overrides OLLAMA_MODEL in .env), e.g. qwen2.5:1.5b-instruct.

.PARAMETER Fresh
  Archive the current database to data\archive\ first, so the demo starts with an empty
  review queue and audit log. Nothing is deleted.

.PARAMETER AllowOffline
  Continue without Ollama (the app shows the "LLM offline" banner and routes with embeddings only).

.PARAMETER CopyKey
  Only copy an API key to the clipboard and exit: "user" or "reviewer".

.EXAMPLE
  powershell -ExecutionPolicy Bypass -File scripts\demo.ps1 -Fresh
.EXAMPLE
  powershell -ExecutionPolicy Bypass -File scripts\demo.ps1 -CopyKey reviewer
#>
[CmdletBinding()]
param(
    [string]$Model = "",
    [switch]$Fresh,
    [switch]$AllowOffline,
    [switch]$NoBrowser,
    [ValidateSet("", "user", "reviewer")][string]$CopyKey = "",
    [int]$Port = 8000
)

$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
Set-Location $Root
$Py = Join-Path $Root ".venv\Scripts\python.exe"
$PidFile = Join-Path $Root ".cache\demo-server.pid"
$Base = "http://127.0.0.1:$Port"

function Write-Step([string]$msg) { Write-Host "==> $msg" -ForegroundColor Cyan }
function Write-Ok([string]$msg) { Write-Host "    OK  $msg" -ForegroundColor Green }
function Write-Warn2([string]$msg) { Write-Host "    !!  $msg" -ForegroundColor Yellow }
function Stop-Demo([string]$msg) { Write-Host "    XX  $msg" -ForegroundColor Red; exit 1 }

function Get-EnvValue([string]$name) {
    $envFile = Join-Path $Root ".env"
    if (-not (Test-Path $envFile)) { return $null }
    foreach ($line in Get-Content $envFile) {
        if ($line -match "^\s*$name\s*=\s*(.*)\s*$") { return $Matches[1].Trim('"').Trim("'") }
    }
    return $null
}

function Copy-ApiKey([string]$role) {
    $var = if ($role -eq "reviewer") { "REVIEWER_API_KEYS" } else { "USER_API_KEYS" }
    $raw = Get-EnvValue $var
    if (-not $raw) { Stop-Demo "$var not found in .env (run: .venv\Scripts\python scripts\init_env.py)" }
    $first = ($raw -split ",")[0].Trim()
    $key = ($first -split ":", 2)[1]
    Set-Clipboard -Value $key
    Write-Ok "$role API key copied to the clipboard (paste it into the key field; it is not shown here)"
}

function Test-Url([string]$url, [int]$timeoutSec = 3) {
    try { Invoke-RestMethod -Uri $url -TimeoutSec $timeoutSec -UseBasicParsing | Out-Null; return $true } catch { return $false }
}

if (-not (Test-Path $Py)) { Stop-Demo ".venv not found. Run the setup in README.md first." }
if (-not (Test-Path (Join-Path $Root ".env"))) {
    Write-Step "Creating .env with random API keys"
    & $Py scripts\init_env.py | Out-Null
}

if ($CopyKey) { Copy-ApiKey $CopyKey; exit 0 }

# ---------------------------------------------------------------- already running?
if (Test-Path $PidFile) {
    $oldPid = [int](Get-Content $PidFile -Raw)
    if (Get-Process -Id $oldPid -ErrorAction SilentlyContinue) {
        if ($Fresh -or $Model) { Stop-Demo "The demo server is already running (PID $oldPid). Run scripts\demo_stop.ps1 first to use -Fresh or -Model." }
        Write-Warn2 "The demo server is already running (PID $oldPid); just opening the browser."
        if (-not $NoBrowser) { Start-Process "http://localhost:$Port/"; Start-Process "http://localhost:$Port/review" }
        Copy-ApiKey "user"
        exit 0
    }
    Remove-Item $PidFile -Force
}
if (Test-Url "$Base/api/status") { Stop-Demo "Something else is already serving port $Port. Stop it first or use -Port." }

# ---------------------------------------------------------------- 1. Ollama
if ($Model) { $env:OLLAMA_MODEL = $Model }
$ollamaUrl = Get-EnvValue "OLLAMA_BASE_URL"; if (-not $ollamaUrl) { $ollamaUrl = "http://127.0.0.1:11434" }
$modelName = $env:OLLAMA_MODEL; if (-not $modelName) { $modelName = Get-EnvValue "OLLAMA_MODEL" }; if (-not $modelName) { $modelName = "qwen2.5:7b-instruct" }
$llmReady = $false

Write-Step "Checking Ollama at $ollamaUrl (model: $modelName)"
if (-not (Test-Url "$ollamaUrl/api/version")) {
    $app = Join-Path $env:LOCALAPPDATA "Programs\Ollama\ollama app.exe"
    if (Test-Path $app) {
        Write-Warn2 "Ollama is not running; starting the Ollama app..."
        Start-Process -FilePath $app
        for ($i = 0; $i -lt 30 -and -not (Test-Url "$ollamaUrl/api/version"); $i++) { Start-Sleep -Seconds 1 }
    }
}
if (Test-Url "$ollamaUrl/api/version") {
    $tags = Invoke-RestMethod -Uri "$ollamaUrl/api/tags" -TimeoutSec 5 -UseBasicParsing
    $names = @($tags.models | ForEach-Object { $_.name })
    if ($names -contains $modelName -or $names -contains "${modelName}:latest") {
        Write-Ok "Ollama is running and $modelName is pulled"
        # ------------------------------------------------------------ 2. warm-up
        Write-Step "Warming up $modelName (one classification call; the first load can take a minute on CPU)"
        & $Py scripts\warmup.py
        if ($LASTEXITCODE -eq 0) { $llmReady = $true } else { Write-Warn2 "Warm-up failed; the app will fall back to embeddings + review if the model stays slow." }
    } else {
        $msg = "Model $modelName is not pulled. Run: ollama pull $modelName"
        if ($AllowOffline) { Write-Warn2 $msg } else { Stop-Demo "$msg   (or re-run with -AllowOffline)" }
    }
} elseif ($AllowOffline) {
    Write-Warn2 "Ollama is not running. Continuing in LLM-offline mode (-AllowOffline)."
} else {
    Stop-Demo "Ollama is not running. Start the Ollama app, or re-run with -AllowOffline to demo the offline fallback."
}

# ---------------------------------------------------------------- fresh database (archive, never delete)
if ($Fresh) {
    $db = Join-Path $Root "data\intent_router.db"
    if (Test-Path $db) {
        $archive = Join-Path $Root "data\archive"
        New-Item -ItemType Directory -Force $archive | Out-Null
        $stamp = Get-Date -Format "yyyyMMdd-HHmmss"
        foreach ($suffix in @("", "-wal", "-shm")) {
            if (Test-Path "$db$suffix") { Move-Item "$db$suffix" (Join-Path $archive "intent_router-$stamp.db$suffix") }
        }
        Write-Ok "Previous database archived to data\archive\intent_router-$stamp.db"
    }
}

# ---------------------------------------------------------------- 3. server
Write-Step "Starting the server on $Base"
New-Item -ItemType Directory -Force (Join-Path $Root ".cache") | Out-Null
$env:PYTHONIOENCODING = "utf-8"
if (Test-Path (Join-Path $Root ".cache\hf\hub\models--sentence-transformers--all-MiniLM-L6-v2")) { $env:HF_HUB_OFFLINE = "1" }
$proc = Start-Process -FilePath $Py -ArgumentList @("-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", "$Port", "--log-level", "warning") `
    -WorkingDirectory $Root -WindowStyle Hidden -PassThru `
    -RedirectStandardOutput (Join-Path $Root ".cache\server.out.log") -RedirectStandardError (Join-Path $Root ".cache\server.log")
Set-Content -Path $PidFile -Value $proc.Id -Encoding ascii

$up = $false
for ($i = 0; $i -lt 120; $i++) {
    if ($proc.HasExited) { break }
    if (Test-Url "$Base/api/status" 2) { $up = $true; break }
    Start-Sleep -Milliseconds 500
}
if (-not $up) {
    Get-Content (Join-Path $Root ".cache\server.log") -Tail 15 -ErrorAction SilentlyContinue
    Remove-Item $PidFile -Force -ErrorAction SilentlyContinue
    Stop-Demo "The server did not start (log above, full log in .cache\server.log)."
}
$status = Invoke-RestMethod -Uri "$Base/api/status" -TimeoutSec 5 -UseBasicParsing
Write-Ok "Server running (PID $($proc.Id)); embedder: $($status.embedder); PII: $($status.pii_backend)"
if ($status.llm_online) { Write-Ok "LLM online: $($status.llm_model)" } else { Write-Warn2 "LLM offline: $($status.llm_detail)" }

# ---------------------------------------------------------------- 4. browser + key
if (-not $NoBrowser) {
    Start-Process "http://localhost:$Port/"
    Start-Process "http://localhost:$Port/review"
}
Copy-ApiKey "user"
Write-Host ""
Write-Host "Demo ready:  http://localhost:$Port/   |   review: http://localhost:$Port/review   |   docs: http://localhost:$Port/docs"
Write-Host "Reviewer key:  scripts\demo.ps1 -CopyKey reviewer        Stop:  scripts\demo_stop.ps1"
