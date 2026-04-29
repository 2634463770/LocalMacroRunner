$ErrorActionPreference = "Stop"

$Root = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $Root

Write-Host "Installing runtime dependencies..."
py -3 -m pip install -r requirements-macro.txt

Write-Host "Installing PyInstaller..."
py -3 -m pip install pyinstaller

Write-Host "Building dist\LocalMacroRunner.exe..."
py -3 -m PyInstaller `
  --noconfirm `
  --clean `
  --onefile `
  --windowed `
  --name LocalMacroRunner `
  --paths "$Root\scripts" `
  --add-data "$Root\macros\example_macro.json;macros" `
  --add-data "$Root\docs\local-macro-runner.md;docs" `
  "$Root\scripts\macro_launcher.py"

New-Item -ItemType Directory -Force -Path "$Root\dist\macros" | Out-Null
Copy-Item -LiteralPath "$Root\macros\example_macro.json" -Destination "$Root\dist\macros\example_macro.json" -Force

Write-Host ""
Write-Host "Done: $Root\dist\LocalMacroRunner.exe"
Write-Host "Example macro copied to: $Root\dist\macros\example_macro.json"
