$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot
if (-not $env:VERITAS_RESULTS) {
    $env:VERITAS_RESULTS = Join-Path $PSScriptRoot "results\sprint6_pilot_v4"
}
& .\.venv\Scripts\python.exe -m uvicorn src.api:app --host 127.0.0.1 --port 8000 --reload
