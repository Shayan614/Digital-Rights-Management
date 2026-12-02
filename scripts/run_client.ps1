param(
    [string]$Package = 'distribution/SecurePlay-Distribution',
    [string]$Server = 'https://localhost:8443',
    [string]$Ca,
    [switch]$DevHttp
)
$ErrorActionPreference = 'Stop'
Push-Location (Split-Path -Parent $PSScriptRoot)
try {
    $playerArgs = @('--server', $Server)
    if ($Ca) { $playerArgs += @('--ca', $Ca) }
    if ($DevHttp) { $playerArgs += '--dev-http' }
    uv run --locked python (Join-Path $Package 'launcher.py') @playerArgs
    if ($LASTEXITCODE -ne 0) { throw 'Launcher exited with an error.' }
} finally {
    Pop-Location
}
