param(
    [string]$Version = '1.0.0',
    [string]$Output = 'distribution/SecurePlay-Distribution'
)
$ErrorActionPreference = 'Stop'
Push-Location (Split-Path -Parent $PSScriptRoot)
try {
    uv run --locked python -m publisher.package_game --version $Version --output $Output
    if ($LASTEXITCODE -ne 0) { throw 'Packaging failed.' }
    uv run --locked python -m server.main --register $Output
    if ($LASTEXITCODE -ne 0) { throw 'Registration failed. Register the existing package once configuration is fixed.' }
} finally {
    Pop-Location
}
