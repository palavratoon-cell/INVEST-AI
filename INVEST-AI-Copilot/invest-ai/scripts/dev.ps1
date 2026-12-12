#Requires -Version 5.1
<#
.SYNOPSIS
  Equivalente do Makefile para Windows (PowerShell). Requer Docker Desktop (WSL2) já instalado.
.EXAMPLE
  ./scripts/dev.ps1 init ; ./scripts/dev.ps1 up ; ./scripts/dev.ps1 test
#>
param(
  [Parameter(Position = 0)]
  [ValidateSet('init', 'models', 'up', 'migrate', 'seed-demo', 'test', 'down', 'logs', 'ps', 'lint', 'backfill')]
  [string]$Target = 'ps'
)
$ErrorActionPreference = 'Stop'
Set-Location (Join-Path $PSScriptRoot '..')

function Invoke-Compose {
  & docker compose @args
  if ($LASTEXITCODE -ne 0) { throw "docker compose $($args -join ' ') falhou ($LASTEXITCODE)" }
}

function New-EnvFile {
  if (Test-Path .env) { Write-Host '.env já existe — mantido.'; return }
  $bytes = New-Object byte[] 24
  [System.Security.Cryptography.RandomNumberGenerator]::Create().GetBytes($bytes)
  $password = -join ($bytes | ForEach-Object { $_.ToString('x2') })
  (Get-Content .env.example) -replace '^POSTGRES_PASSWORD=.*', "POSTGRES_PASSWORD=$password" |
    Set-Content -Encoding ascii .env
  Write-Host '.env criado. Informe BRAPI_TOKEN nele para sair do modo DEMO.'
}

switch ($Target) {
  'init'      { New-EnvFile; Invoke-Compose build; Invoke-Compose --profile init up -d ollama; Invoke-Compose --profile init run --rm ollama-init }
  'models'    { Invoke-Compose --profile init run --rm ollama-init }
  'up'        { Invoke-Compose up -d --build }
  'migrate'   { Invoke-Compose run --rm migrate }
  'seed-demo' { Invoke-Compose run --rm backend python -m app.cli seed-demo }
  'backfill'  { Invoke-Compose run --rm backend python -m app.cli backfill }
  'test'      { Invoke-Compose --profile test run --rm --build backend-test }
  'lint'      { Invoke-Compose --profile test run --rm --build backend-test ruff check . }
  'down'      { Invoke-Compose down }
  'logs'      { Invoke-Compose logs -f --tail=100 }
  'ps'        { Invoke-Compose ps }
}
