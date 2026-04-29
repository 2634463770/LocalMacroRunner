param(
  [Parameter(Mandatory = $true)]
  [string]$Owner,

  [string]$Repo = "LocalMacroRunner",

  [ValidateSet("public", "private", "internal")]
  [string]$Visibility = "public",

  [string]$Tag = "v0.1.0"
)

$ErrorActionPreference = "Stop"

$Root = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $Root

$GhCommand = Get-Command gh -ErrorAction SilentlyContinue
if (-not $GhCommand -and (Test-Path "C:\Program Files\GitHub CLI\gh.exe")) {
  $GhCommand = Get-Item "C:\Program Files\GitHub CLI\gh.exe"
}
if (-not $GhCommand) {
  throw "GitHub CLI 'gh' is not installed. Install it first: winget install --id GitHub.cli"
}
$Gh = if ($GhCommand.PSObject.Properties.Name -contains "Source" -and $GhCommand.Source) {
  $GhCommand.Source
} else {
  $GhCommand.FullName
}

& $Gh auth status | Out-Host

if (-not (Test-Path "$Root\dist\LocalMacroRunner.exe")) {
  Write-Host "dist\LocalMacroRunner.exe not found. Building it first..."
  powershell -ExecutionPolicy Bypass -File "$Root\build_macro_exe.ps1"
}

if (-not (Test-Path "$Root\.git")) {
  git init
  git branch -M main
}

if (-not (git config user.name)) {
  git config user.name $Owner
}
if (-not (git config user.email)) {
  git config user.email "$Owner@users.noreply.github.com"
}

git add README.md RELEASE_NOTES.md .gitignore requirements-macro.txt build_macro_exe.ps1 publish_to_github.ps1
git add scripts\macro_runner.py scripts\macro_launcher.py
git add macros\example_macro.json
git add docs\local-macro-runner.md
git add tests\test_macro_runner.py

git diff --cached --quiet
if ($LASTEXITCODE -ne 0) {
  git commit -m "Publish LocalMacroRunner"
} else {
  Write-Host "No staged source changes to commit."
}

$FullName = "$Owner/$Repo"
$remoteExists = (git remote) -contains "origin"
if (-not $remoteExists) {
  if ($Visibility -eq "private") {
    & $Gh repo create $FullName --source "$Root" --remote origin --push --private
  } elseif ($Visibility -eq "internal") {
    & $Gh repo create $FullName --source "$Root" --remote origin --push --internal
  } else {
    & $Gh repo create $FullName --source "$Root" --remote origin --push --public
  }
} else {
  git push -u origin main
}

$releaseExists = $false
try {
  & $Gh release view $Tag --repo $FullName *> $null
  if ($LASTEXITCODE -eq 0) {
    $releaseExists = $true
  }
} catch {
  $releaseExists = $false
}

if ($releaseExists) {
  & $Gh release upload $Tag "$Root\dist\LocalMacroRunner.exe" --repo $FullName --clobber
} else {
  & $Gh release create $Tag "$Root\dist\LocalMacroRunner.exe" `
    --repo $FullName `
    --title "LocalMacroRunner $Tag" `
    --notes-file "$Root\RELEASE_NOTES.md"
}

Write-Host ""
Write-Host "Published:"
Write-Host "https://github.com/$FullName"
Write-Host "Release:"
Write-Host "https://github.com/$FullName/releases/tag/$Tag"
