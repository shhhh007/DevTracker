param(
  [string]$PythonExe = "",
  [switch]$SkipVSCodeExtension
)

$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $root

function Find-Python {
  if ($PythonExe -and (Test-Path $PythonExe)) { return $PythonExe }
  $candidates = @(
    "python3.14",
    "python",
    "py -3.14",
    "py -3",
    "$env:LOCALAPPDATA\Programs\Python\Python314\python.exe",
    "$env:USERPROFILE\.local\bin\python3.14.exe"
  )
  foreach ($c in $candidates) {
    try {
      if ($c -like "py *") {
        $v = & py -3.14 --version 2>$null
        if ($LASTEXITCODE -eq 0) { return "py -3.14" }
      } else {
        $cmd = Get-Command $c -ErrorAction SilentlyContinue
        if ($cmd) { return $cmd.Source }
      }
    } catch {}
  }
  throw "Python 3.12+ not found. Install Python and re-run install.ps1."
}

$py = Find-Python
Write-Host "Using Python: $py"

if (-not (Test-Path ".venv")) {
  Write-Host "Creating virtual environment..."
  if ($py -eq "py -3.14") { & py -3.14 -m venv .venv } else { & $py -m venv .venv }
}

$venvPy = Join-Path $root ".venv\Scripts\python.exe"
if (-not (Test-Path $venvPy)) { $venvPy = Join-Path $root ".venv\bin\python" }

Write-Host "Installing backend dependencies..."
& $venvPy -m pip install --upgrade pip
& $venvPy -m pip install -r backend/requirements.txt

if (-not (Test-Path ".env")) {
  Copy-Item ".env.example" ".env"
  Write-Host "Created .env from .env.example"
}

# Register startup task (current user, no admin)
$taskName = "DevTracker"
$startScript = Join-Path $root "start.ps1"
$action = New-ScheduledTaskAction -Execute "powershell.exe" -Argument "-NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File `"$startScript`""
$trigger = New-ScheduledTaskTrigger -AtLogOn -User $env:USERNAME
$settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -StartWhenAvailable
try {
  Register-ScheduledTask -TaskName $taskName -Action $action -Trigger $trigger -Settings $settings -Force -ErrorAction Stop | Out-Null
  Write-Host "Scheduled task '$taskName' registered for logon."
} catch {
  Write-Warning "Could not register scheduled task automatically: $($_.Exception.Message)"
  Write-Warning "You can run start.ps1 manually or register the task yourself."
}

if (-not $SkipVSCodeExtension) {
  try {
    & (Join-Path $root "install-vscode-extension.ps1")
  } catch {
    Write-Warning "VS Code extension build/install skipped due to error: $($_.Exception.Message)"
    Write-Warning "Backend installation is still complete. You can run install-vscode-extension.ps1 later."
  }
}

Write-Host "Install complete."
Write-Host "Next: run .\start.ps1 to start the backend and open dashboard at http://127.0.0.1:8765"
