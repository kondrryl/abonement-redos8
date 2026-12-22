[CmdletBinding()]
param([ValidateSet("demo","check","browser")][string]$Mode="demo")
$ErrorActionPreference="Stop"
Set-Location -LiteralPath (Split-Path -Parent $PSScriptRoot)
$python=Join-Path $PWD ".venv\Scripts\python.exe"
if (!(Test-Path -LiteralPath $python)) {
    if (Get-Command python -ErrorAction SilentlyContinue) { & python -m venv .venv }
    else { & py -3 -m venv .venv }
    if ($LASTEXITCODE) { throw "Python 3.11-3.15 required" }
}
& $python -m pip install -r requirements.txt
if ($LASTEXITCODE) { throw "pip install failed" }
if ($Mode -eq "browser") {
    & $python -m pip install playwright
    if ($LASTEXITCODE) { throw "playwright install failed" }
    & $python -m playwright install chromium
    if ($LASTEXITCODE) { throw "Chromium install failed" }
    & $python -m tests.browser
} else {
    & $python -m library $Mode
}
exit $LASTEXITCODE
