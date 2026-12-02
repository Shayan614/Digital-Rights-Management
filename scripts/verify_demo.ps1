$ErrorActionPreference = 'Stop'
Push-Location (Split-Path -Parent $PSScriptRoot)
try {
    uv run --locked pytest -q tests/test_crypto.py tests/test_api.py tests/test_release.py tests/test_grant.py tests/test_tls_integration.py tests/test_universal.py
    if ($LASTEXITCODE -ne 0) { throw 'Demo verification failed.' }
} finally {
    Pop-Location
}
