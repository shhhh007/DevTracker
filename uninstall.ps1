$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $root

# Stop running process
& (Join-Path $root "stop.ps1")

# Remove scheduled task
$taskName = "DevTracker"
try {
  Unregister-ScheduledTask -TaskName $taskName -Confirm:$false -ErrorAction Stop
  Write-Host "Scheduled task '$taskName' removed."
} catch {
  Write-Host "Scheduled task '$taskName' not found or could not be removed."
}

Write-Host "Uninstall complete. Project files and local data were NOT deleted."
Write-Host "To remove local data, delete: $env:USERPROFILE\.devtracker and the project folder."
