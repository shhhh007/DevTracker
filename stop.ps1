$ErrorActionPreference = "Continue"
$root = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $root

$stopped = @{}
$pidFile = Join-Path $root ".devtracker.pid"

# 1. Try PID recorded by start.ps1 (do NOT use $PID - it is a read-only automatic variable).
if (Test-Path $pidFile) {
  $raw = Get-Content $pidFile -ErrorAction SilentlyContinue | Select-Object -First 1
  $procId = 0
  if ($raw -and [int]::TryParse($raw.Trim(), [ref]$procId) -and $procId -gt 0 -and $procId -ne $PID) {
    $p = Get-Process -Id $procId -ErrorAction SilentlyContinue
    if ($p -and $p.ProcessName -notmatch '^powershell$|^pwsh$') {
      try {
        Stop-Process -Id $procId -Force -ErrorAction Stop
        $stopped[$procId] = $true
        Write-Host "Stopped DevTracker backend (PID $procId)."
      } catch {
        Write-Host "Could not stop PID ${procId}: $($_.Exception.Message)"
      }
    }
  }
  Remove-Item $pidFile -Force -ErrorAction SilentlyContinue
}

# 2. Also stop python/uvicorn processes running `-m uvicorn devtracker.main:app`.
# Restrict by executable Name so shells running inline scripts mentioning
# "devtracker.main:app" in their command line are never matched or killed.
$procs = @(Get-CimInstance Win32_Process | Where-Object {
  $_.ProcessId -ne $PID -and
  ($_.Name -in @("python.exe", "pythonw.exe", "uvicorn.exe")) -and
  $_.CommandLine -and
  $_.CommandLine -match "uvicorn(\s|.*\s)devtracker\.main:app"
})
foreach ($p in $procs) {
  if (-not $stopped.ContainsKey([int]$p.ProcessId)) {
    try {
      Stop-Process -Id $p.ProcessId -Force -ErrorAction Stop
      $stopped[[int]$p.ProcessId] = $true
      Write-Host "Stopped DevTracker process PID $($p.ProcessId)."
    } catch {}
  }
}

if ($stopped.Count -eq 0) {
  Write-Host "DevTracker backend is not running."
}
