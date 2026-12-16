<#
.SYNOPSIS
  Stop the Intent Router demo server started by scripts\demo.ps1.

.DESCRIPTION
  Stops only the server process recorded in .cache\demo-server.pid, after checking that it really
  is this project's uvicorn process. Ollama itself is left running (it is your app);
  -UnloadModel asks Ollama to free the model's RAM.

.EXAMPLE
  powershell -ExecutionPolicy Bypass -File scripts\demo_stop.ps1 -UnloadModel
#>
[CmdletBinding()]
param([switch]$UnloadModel)

$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
$PidFile = Join-Path $Root ".cache\demo-server.pid"

if (Test-Path $PidFile) {
    $serverPid = [int](Get-Content $PidFile -Raw)
    $p = Get-CimInstance Win32_Process -Filter "ProcessId = $serverPid" -ErrorAction SilentlyContinue
    if ($p -and $p.CommandLine -like "*uvicorn*app.main:app*") {
        Stop-Process -Id $serverPid -Force
        Write-Host "Stopped the demo server (PID $serverPid)." -ForegroundColor Green
    } elseif ($p) {
        Write-Host "PID $serverPid is not the demo server (it is: $($p.Name)); leaving it alone." -ForegroundColor Yellow
    } else {
        Write-Host "The demo server (PID $serverPid) is not running."
    }
    Remove-Item $PidFile -Force
} else {
    Write-Host "No demo server PID file found (.cache\demo-server.pid); nothing to stop."
}

if ($UnloadModel) {
    $url = "http://127.0.0.1:11434"
    $model = $env:OLLAMA_MODEL
    $envFile = Join-Path $Root ".env"
    if (Test-Path $envFile) {
        foreach ($line in Get-Content $envFile) {
            if ($line -match "^\s*OLLAMA_BASE_URL\s*=\s*(.+)$") { $url = $Matches[1].Trim() }
            if (-not $model -and $line -match "^\s*OLLAMA_MODEL\s*=\s*(.+)$") { $model = $Matches[1].Trim() }
        }
    }
    try {
        $loaded = (Invoke-RestMethod -Uri "$url/api/ps" -TimeoutSec 5 -UseBasicParsing).models
        foreach ($m in $loaded) {
            $body = @{ model = $m.name; keep_alive = 0 } | ConvertTo-Json
            Invoke-RestMethod -Uri "$url/api/generate" -Method Post -Body $body -ContentType "application/json" -TimeoutSec 30 -UseBasicParsing | Out-Null
            Write-Host "Unloaded $($m.name) from RAM." -ForegroundColor Green
        }
        if (-not $loaded) { Write-Host "No models loaded in Ollama." }
    } catch {
        Write-Host "Could not reach Ollama to unload models: $($_.Exception.Message)" -ForegroundColor Yellow
    }
}
