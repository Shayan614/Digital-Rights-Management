param(
    [string]$Version = '1.0.0',
    [ValidateSet('Snake', 'Pong')]
    [string]$Game = 'Snake',
    [string]$Output
)
$ErrorActionPreference = 'Stop'
Push-Location (Split-Path -Parent $PSScriptRoot)
try {
    if ($Game -eq 'Snake') {
        $gameId = 'secureplay-snake'
        $gameFile = 'publisher/game_source/snake.py'
        if (-not $Output) { $Output = 'distribution/SecurePlay-Distribution' }
    } else {
        $gameId = 'secureplay-pong'
        $gameFile = 'publisher/game_source/pong.py'
        if (-not $Output) { $Output = 'distribution/SecurePlay-Pong' }
    }
    uv run --locked python -m publisher.package_game --version $Version --output $Output --source $gameFile --game-id $gameId --title "SecurePlay $Game"
    if ($LASTEXITCODE -ne 0) { throw 'Packaging failed.' }
    uv run --locked python -m server.main --register $Output
    if ($LASTEXITCODE -ne 0) { throw 'Registration failed. Register the existing package once configuration is fixed.' }
} finally {
    Pop-Location
}
