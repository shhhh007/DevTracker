param(
  [switch]$NoBrowser,
  [switch]$Restart
)

$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $root

$venvPy = Join-Path $root ".venv\Scripts\python.exe"
if (-not (Test-Path $venvPy)) { $venvPy = Join-Path $root ".venv\bin\python" }
if (-not (Test-Path $venvPy)) { throw "Virtual environment not found. Run install.ps1 first." }

# Load .env if present (simple KEY=VALUE)
$envFile = Join-Path $root ".env"
if (Test-Path $envFile) {
  Get-Content $envFile | ForEach-Object {
    $line = $_.Trim()
    if (-not $line -or $line.StartsWith("#")) { return }
    $idx = $line.IndexOf("=")
    if ($idx -lt 1) { return }
    $k = $line.Substring(0, $idx).Trim()
    $v = $line.Substring($idx + 1).Trim()
    if ($k -and -not (Test-Path "Env:$k")) { Set-Item -Path "Env:$k" -Value $v }
  }
}

$hostAddr = if ($env:BACKEND_HOST) { $env:BACKEND_HOST } else { "127.0.0.1" }
$port = if ($env:BACKEND_PORT) { $env:BACKEND_PORT } else { "8765" }
$logDir = Join-Path $root "logs"
New-Item -ItemType Directory -Force -Path $logDir | Out-Null
$log = Join-Path $logDir "backend.log"
$err = Join-Path $logDir "backend.err.log"

if ($Restart) {
  & (Join-Path $root "stop.ps1")
  Start-Sleep -Milliseconds 500
}

# Don't start a second instance
try {
  $health = Invoke-WebRequest -UseBasicParsing -Uri "http://$hostAddr`:$port/api/health" -TimeoutSec 2
  if ($health.StatusCode -eq 200) {
    # Keep .devtracker.pid pointing to a real uvicorn process for stop.ps1.
    $running = Get-CimInstance Win32_Process | Where-Object { $_.CommandLine -match "uvicorn.*devtracker\.main:app" } | Select-Object -First 1
    if ($running) { $running.ProcessId | Set-Content -Path (Join-Path $root ".devtracker.pid") -Encoding ascii }
    Write-Host "DevTracker backend already running at http://$hostAddr`:$port (use -Restart to reload code)"
    if (-not $NoBrowser) { Start-Process "http://$hostAddr`:$port" }
    exit 0
  }
} catch {}

Write-Host "Starting DevTracker backend on http://$hostAddr`:$port ..."
$proc = Start-Process -FilePath $venvPy -ArgumentList "-m", "uvicorn", "devtracker.main:app", "--host", $hostAddr, "--port", $port -WorkingDirectory (Join-Path $root "backend") -RedirectStandardOutput $log -RedirectStandardError $err -PassThru -WindowStyle Hidden
$proc.Id | Set-Content -Path (Join-Path $root ".devtracker.pid") -Encoding ascii

Start-Sleep -Seconds 2
try {
  $health = Invoke-WebRequest -UseBasicParsing -Uri "http://$hostAddr`:$port/api/health" -TimeoutSec 3
  if ($health.StatusCode -eq 200) {
    Write-Host "Backend started (PID $($proc.Id)). Dashboard: http://$hostAddr`:$port"
    if (-not $NoBrowser) { Start-Process "http://$hostAddr`:$port" }
    exit 0
  }
} catch {}

Write-Warning "Backend process started but health check did not respond yet. Check logs: $log"
