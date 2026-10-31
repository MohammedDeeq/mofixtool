# Build the Mofixtool desktop app. Run from the repo root:
#   powershell -ExecutionPolicy Bypass -File packaging\build.ps1
# Output: dist\Mofixtool\Mofixtool.exe  (double-click to launch, no command line)
$ErrorActionPreference = "Stop"
Set-Location (Split-Path $PSScriptRoot -Parent)
python -m PyInstaller --noconfirm packaging\Mofixtool.spec
Write-Host ""
Write-Host "Done -> dist\Mofixtool\Mofixtool.exe" -ForegroundColor Green
