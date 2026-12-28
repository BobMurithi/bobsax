$ErrorActionPreference = "Stop"
$TerminalDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$EnvPath = Join-Path $TerminalDir ".env"
$ExamplePath = Join-Path $TerminalDir ".env.example"

if (Test-Path $EnvPath) {
    Write-Host "terminal/.env already exists. Keeping the existing credentials."
    exit 0
}

$rng = [System.Security.Cryptography.RandomNumberGenerator]::Create()
$bytes = New-Object byte[] 48
$rng.GetBytes($bytes)
$rng.Dispose()
$password = [Convert]::ToBase64String($bytes).TrimEnd('=').Replace('+','-').Replace('/','_')

$content = @"
TTYD_USERNAME=bobsave
TTYD_PASSWORD=$password
"@
[System.IO.File]::WriteAllText($EnvPath, $content, [System.Text.UTF8Encoding]::new($false))

$Workspace = Join-Path $TerminalDir "workspace"
New-Item -ItemType Directory -Force -Path $Workspace | Out-Null

Write-Host "Created terminal/.env with a randomly generated credential."
Write-Host "Keep this file private. It is excluded from Git."
Write-Host "The terminal workspace is: $Workspace"
Write-Host "Next: run .\\start.ps1"
