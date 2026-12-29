param(
  [switch]$SkipInstall
)

$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $MyInvocation.MyCommand.Path
$extDir = Join-Path $root "vscode-extension"
$vsixPath = Join-Path $extDir "devtracker-vscode.vsix"

$npm = Get-Command npm.cmd -ErrorAction SilentlyContinue
if (-not $npm) { $npm = Get-Command npm -ErrorAction SilentlyContinue }
if (-not $npm) {
  Write-Warning "npm not found; skipping VS Code extension build. Install Node.js 20+ and re-run."
  exit 0
}

Write-Host "Building VS Code extension VSIX..."
Push-Location $extDir
try {
  & $npm.Source install --no-audit --no-fund
  if ($LASTEXITCODE -ne 0) { throw "npm install failed (exit $LASTEXITCODE)" }
  & $npm.Source run package
  if ($LASTEXITCODE -ne 0) { throw "npm run package failed (exit $LASTEXITCODE)" }
} finally {
  Pop-Location
}

if (-not (Test-Path $vsixPath)) {
  throw "VSIX was not produced at $vsixPath"
}

if ($SkipInstall) {
  Write-Host "VSIX built at $vsixPath"
  exit 0
}

$codePath = $null
$codeCmd = Get-Command code.cmd -ErrorAction SilentlyContinue
if ($codeCmd) {
  $codePath = $codeCmd.Source
} elseif (Test-Path "$env:LOCALAPPDATA\Programs\Microsoft VS Code\bin\code.cmd") {
  $codePath = "$env:LOCALAPPDATA\Programs\Microsoft VS Code\bin\code.cmd"
} elseif (Test-Path "C:\Program Files\Microsoft VS Code\bin\code.cmd") {
  $codePath = "C:\Program Files\Microsoft VS Code\bin\code.cmd"
}

if (-not $codePath) {
  Write-Warning "VS Code CLI (code.cmd) not found. Install manually with: code --install-extension `"$vsixPath`""
  exit 0
}

Write-Host "Installing VSIX into Visual Studio Code ($codePath)..."
& $codePath --install-extension $vsixPath --force
if ($LASTEXITCODE -ne 0) {
  Write-Warning "code --install-extension failed (exit $LASTEXITCODE)"
  exit 0
}

$installed = & $codePath --list-extensions 2>$null | Where-Object { $_ -eq "devtracker.devtracker-vscode" }
if ($installed) {
  Write-Host "Verified: devtracker.devtracker-vscode is installed in VS Code."
} else {
  Write-Warning "VSIX command succeeded but devtracker.devtracker-vscode not listed yet."
}
Write-Host "If VS Code is already open, run 'Developer: Reload Window' (or restart VS Code) to activate the extension."
