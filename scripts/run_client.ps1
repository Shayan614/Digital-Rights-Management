param(
    [string]$Package,
    [string]$Server = 'https://localhost:8443',
    [string]$PublisherKey = 'distribution/SecurePlay-Distribution/publisher_public_key.pem',
    [string]$Ca,
    [string]$Library,
    [switch]$DevHttp
)
$ErrorActionPreference = 'Stop'
Push-Location (Split-Path -Parent $PSScriptRoot)
try {
    $playerArgs = @('--server', $Server, '--publisher-key', $PublisherKey)
    if ($Package) { $playerArgs += @('--package', $Package) }
    if ($Library) { $playerArgs += @('--library', $Library) }
    if ($Ca) { $playerArgs += @('--ca', $Ca) }
    if ($DevHttp) { $playerArgs += '--dev-http' }
    uv run --locked python -m client.launcher @playerArgs
    if ($LASTEXITCODE -ne 0) { throw 'Launcher exited with an error.' }
} finally {
    Pop-Location
}
