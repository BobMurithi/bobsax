$ErrorActionPreference = "Stop"
$TerminalDir = Split-Path -Parent $MyInvocation.MyCommand.Path
Push-Location $TerminalDir
try {
    docker compose --env-file .env -f compose.yaml down
    if ($LASTEXITCODE -ne 0) { throw "Docker Compose could not stop the terminal." }
    Write-Host "Terminal container stopped. The named home volume and workspace files were preserved."
    Write-Host "Stopping the container ends running processes; use this only when you intend to stop the terminal service."
}
finally {
    Pop-Location
}
