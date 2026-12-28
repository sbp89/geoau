<#
.SYNOPSIS
    Despliega GeoAu (FastAPI + uvicorn + uv) al VPS de CloudPanel desde Windows.

.DESCRIPTION
    Se conecta por SSH al VPS (puerto 5009) con la llave dedicada
    `id_ed25519_geoau`, ejecuta `bash scripts/deploy-vps.sh` en el directorio
    remoto del sitio y valida smoke tests públicos contra `https://geoau.app`.

.EXAMPLE
    .\scripts\deploy-vps.ps1

.EXAMPLE
    .\scripts\deploy-vps.ps1 -RemoteDir /home/geoau/htdocs/www.geoau.app -SkipSmokeTest
#>
[CmdletBinding()]
param(
    [string]$VpsHost = $(if ($env:VPS_HOST) { $env:VPS_HOST } else { "168.197.50.71" }),
    [int]$VpsPort = $(if ($env:VPS_PORT) { [int]$env:VPS_PORT } else { 5009 }),
    [string]$VpsUser = $(if ($env:VPS_USER) { $env:VPS_USER } else { "geo-au" }),
    [string]$RemoteDir = $(if ($env:VPS_APP_DIR) { $env:VPS_APP_DIR } else { "/home/geoau/htdocs/www.geoau.app" }),
    [string]$SshKey = $(if ($env:VPS_SSH_KEY_PATH) { $env:VPS_SSH_KEY_PATH } else { Join-Path $env:USERPROFILE ".ssh\id_ed25519_geoau" }),
    [string]$SiteUrl = $(if ($env:SITE_URL) { $env:SITE_URL } else { "https://geoau.app" }),
    [switch]$SkipSmokeTest
)

Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"
[Net.ServicePointManager]::SecurityProtocol = [Net.ServicePointManager]::SecurityProtocol -bor [Net.SecurityProtocolType]::Tls12

$SiteUrl = $SiteUrl.TrimEnd("/")

function Require-Command {
    param([string]$Name)
    if (-not (Get-Command $Name -ErrorAction SilentlyContinue)) {
        throw "Comando requerido no encontrado en PATH: '$Name'."
    }
}

Write-Host "==> GeoAu — Despliegue VPS ($VpsUser@${VpsHost}:${VpsPort})" -ForegroundColor Cyan
Write-Host "    Destino : $RemoteDir"
Write-Host "    URL     : $SiteUrl"

Require-Command "ssh"

if (-not (Test-Path -LiteralPath $SshKey)) {
    throw "No se encontró la llave SSH privada en '$SshKey'. Generarla o indicar -SshKey."
}

$SshArgs = @(
    "-i", $SshKey,
    "-p", "$VpsPort",
    "-o", "BatchMode=yes",
    "-o", "StrictHostKeyChecking=accept-new",
    "-o", "ConnectTimeout=15"
)

$RemoteDirSingleQuoted = "'" + $RemoteDir.Replace("'", "'""'""'") + "'"
$RemoteCommand = "export PATH=""`$HOME/.local/bin:`$PATH:/usr/local/bin"" && cd $RemoteDirSingleQuoted && APP_DIR=$RemoteDirSingleQuoted bash scripts/deploy-vps.sh"

Write-Host "`n==> [1/2] Ejecutando scripts/deploy-vps.sh en el VPS..." -ForegroundColor Yellow
& ssh @SshArgs "${VpsUser}@${VpsHost}" $RemoteCommand
if ($LASTEXITCODE -ne 0) {
    throw "Falló la ejecución remota de scripts/deploy-vps.sh (exit code $LASTEXITCODE)."
}

if (-not $SkipSmokeTest) {
    Write-Host "`n==> [2/2] Ejecutando smoke tests públicos en $SiteUrl..." -ForegroundColor Yellow

    $HealthUrl = "$SiteUrl/api/health"
    $HealthResp = Invoke-WebRequest -Uri $HealthUrl -UseBasicParsing -TimeoutSec 20
    if ($HealthResp.StatusCode -ne 200) {
        throw "Smoke test fallido: $HealthUrl devolvió HTTP $($HealthResp.StatusCode)."
    }

    $HealthJson = $HealthResp.Content | ConvertFrom-Json
    if ($HealthJson.status -ne "online" -or $HealthJson.system -ne "GeoAu") {
        throw "Smoke test fallido: payload inesperado en $HealthUrl -> $($HealthResp.Content)"
    }
    Write-Host "    [OK] GET /api/health -> HTTP 200 | status=$($HealthJson.status) | system=$($HealthJson.system) | version=$($HealthJson.version)" -ForegroundColor Green

    $RootResp = Invoke-WebRequest -Uri "$SiteUrl/" -UseBasicParsing -TimeoutSec 20
    if ($RootResp.StatusCode -ne 200) {
        throw "Smoke test fallido: $SiteUrl/ devolvió HTTP $($RootResp.StatusCode)."
    }
    if ($RootResp.Content -notmatch "GeoAu") {
        throw "Smoke test fallido: $SiteUrl/ no contiene 'GeoAu'."
    }
    Write-Host "    [OK] GET / -> HTTP 200 | HSTS: $($RootResp.Headers['Strict-Transport-Security'])" -ForegroundColor Green
} else {
    Write-Host "`n==> [2/2] Smoke test público omitido (-SkipSmokeTest)." -ForegroundColor DarkYellow
}

Write-Host "`n==> Despliegue de GeoAu completado exitosamente en $SiteUrl" -ForegroundColor Green
