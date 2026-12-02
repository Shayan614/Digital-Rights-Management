param(
    [string]$Cert = 'private/tls/server.pem',
    [string]$TlsKey = 'private/tls/server-key.pem',
    [int]$Port = 8443,
    [switch]$DevHttp
)
$ErrorActionPreference = 'Stop'
Push-Location (Split-Path -Parent $PSScriptRoot)
try {
    $serverArgs = @('--port', $Port)
    if ($DevHttp) { $serverArgs += '--dev-http' }
    else { $serverArgs += @('--cert', $Cert, '--tls-key', $TlsKey) }
    uv run --locked python -m server.main @serverArgs
    if ($LASTEXITCODE -ne 0) { throw 'Server exited with an error.' }
} finally {
    Pop-Location
}
