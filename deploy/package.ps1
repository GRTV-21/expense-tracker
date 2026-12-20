# Builds the files to upload to the VM. Run from the project folder in PowerShell:
#
#   powershell -ExecutionPolicy Bypass -File deploy\package.ps1            # code only
#   powershell -ExecutionPolicy Bypass -File deploy\package.ps1 -WithData  # code + data (first move)
#
# Output (in deploy\out\, git-ignored):
#   expense-tracker-app.tar.gz    code only: no secrets, no database. Safe to re-make any time.
#   expense-tracker-data.tar.gz   (-WithData) .env + a consistent copy of the database
#                                 + the session key. SECRET: delete it after uploading.
#
# Stop the app on the laptop before using -WithData, so the copy is the final one.
param([switch]$WithData)

$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root
# Windows's own bsdtar (a GNU tar earlier in PATH, e.g. from Git Bash, mistakes "C:" for a remote host).
$tar = Join-Path (Join-Path $env:SystemRoot "System32") "tar.exe"
$out = Join-Path $PSScriptRoot "out"
New-Item -ItemType Directory -Force $out | Out-Null

# --- Code (no secrets, no data, no virtualenv, no private fixtures) ---
$app = Join-Path $out "expense-tracker-app.tar.gz"
if (Test-Path $app) { Remove-Item $app }
& $tar -czf $app `
    --exclude="__pycache__" --exclude="*.pyc" --exclude="*.egg-info" `
    --exclude="deploy/out" --exclude="app/web/static/banks/originales" `
    app deploy pyproject.toml README.md
if ($LASTEXITCODE -ne 0) { throw "tar failed" }
Write-Host "Code:  $app ($([math]::Round((Get-Item $app).Length / 1KB)) KB)"

if ($WithData) {
    $python = Join-Path $root ".venv\Scripts\python.exe"
    $dbSrc = Join-Path $root ".local\expense_tracker.db"
    foreach ($f in @($python, $dbSrc, (Join-Path $root ".env"))) {
        if (-not (Test-Path $f)) { throw "Missing $f" }
    }

    $stage = Join-Path $out "data-stage"
    if (Test-Path $stage) { Remove-Item -Recurse -Force $stage }
    New-Item -ItemType Directory -Force (Join-Path $stage ".local") | Out-Null

    # Consistent snapshot through SQLite's own backup API (safe even if the app is running).
    $snap = Join-Path $stage ".local\expense_tracker.db"
    & $python -c "import sqlite3,sys; s=sqlite3.connect(sys.argv[1]); d=sqlite3.connect(sys.argv[2]); s.backup(d); d.close(); s.close()" $dbSrc $snap
    if ($LASTEXITCODE -ne 0) { throw "database snapshot failed" }

    Copy-Item (Join-Path $root ".env") (Join-Path $stage ".env")
    $key = Join-Path $root ".local\session_secret"
    if (Test-Path $key) { Copy-Item $key (Join-Path $stage ".local\session_secret") }

    $data = Join-Path $out "expense-tracker-data.tar.gz"
    if (Test-Path $data) { Remove-Item $data }
    & $tar -czf $data -C $stage .
    if ($LASTEXITCODE -ne 0) { throw "tar failed" }
    Remove-Item -Recurse -Force $stage
    Write-Host "Data:  $data  <-- SECRET (contains .env). Delete it after uploading."
}
