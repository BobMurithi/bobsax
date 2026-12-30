$ErrorActionPreference = "Stop"
$TerminalDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$EnvPath = Join-Path $TerminalDir ".env"

if (-not (Test-Path $EnvPath)) {
    throw "Credentials not found. Run .\\setup.ps1 first."
}

docker info *> $null
if ($LASTEXITCODE -ne 0) {
    throw "Docker Desktop is not running. Start Docker Desktop, then run this script again."
}

Push-Location $TerminalDir
try {
    docker compose --env-file .env -f compose.yaml up -d --build
    if ($LASTEXITCODE -ne 0) { throw "Docker Compose failed to start the terminal." }
    Write-Host ""
    Write-Host "BobSave persistent terminal is running."
    Write-Host "Local address: http://127.0.0.1:7681"
    Write-Host "Browser disconnects do not stop the tmux session."
    Write-Host "The service restarts with Docker Desktop unless you stop it."
    Write-Host "Do not publish port 7681 directly. Use Cloudflare Tunnel + Access."
}
finally {
    Pop-Location
}
