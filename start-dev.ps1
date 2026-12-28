$ErrorActionPreference = "Stop"
$backend = Join-Path $PSScriptRoot "backend"
$python = Join-Path $backend ".venv\Scripts\python.exe"
$overlay = Join-Path $backend ".venv-mcp\Scripts\python.exe"
if (Test-Path -LiteralPath $overlay) { $python = $overlay }
if (!(Test-Path -LiteralPath $python)) { throw "Install dependencies per README.md first." }
Push-Location $backend
try {
    & $python -m scripts.dev
    if ($LASTEXITCODE -ne 0) { throw "Local launcher exited with code $LASTEXITCODE." }
} finally {
    Pop-Location
}
