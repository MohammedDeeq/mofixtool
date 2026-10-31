# Create a Desktop shortcut to the built Mofixtool app.
$ErrorActionPreference = "Stop"
$root = Split-Path $PSScriptRoot -Parent
$exe = Join-Path $root "dist\Mofixtool\Mofixtool.exe"
if (-not (Test-Path $exe)) { throw "Build first: packaging\build.ps1 (dist\Mofixtool\Mofixtool.exe lama helin)" }
$desktop = [Environment]::GetFolderPath("Desktop")
$lnk = Join-Path $desktop "Mofixtool.lnk"
$ws = New-Object -ComObject WScript.Shell
$sc = $ws.CreateShortcut($lnk)
$sc.TargetPath = $exe
$sc.WorkingDirectory = Split-Path $exe -Parent
$sc.Description = "Mofixtool - phone repair & diagnostics"
$sc.Save()
Write-Host "Shortcut created: $lnk" -ForegroundColor Green
