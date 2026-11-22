<#
.SYNOPSIS
  Start / stop / check the local portable PostgreSQL 16 used for VerifyAI development.

.DESCRIPTION
  Never deletes or re-initialises data. Paths can be overridden with VERIFYAI_PG_BIN and
  VERIFYAI_PG_DATA. The server is started detached (hidden window) so it survives the
  terminal that launched it.

.EXAMPLE
  .\scripts\dev-db.ps1 start
  .\scripts\dev-db.ps1 status
  .\scripts\dev-db.ps1 stop
#>
param(
  [Parameter(Mandatory = $true)][ValidateSet('start', 'stop', 'status')][string]$Command
)
$ErrorActionPreference = 'Stop'

$pgBin = if ($env:VERIFYAI_PG_BIN) { $env:VERIFYAI_PG_BIN } else { Join-Path $env:USERPROFILE 'pgsql\bin' }
$pgData = if ($env:VERIFYAI_PG_DATA) { $env:VERIFYAI_PG_DATA } else { Join-Path $env:USERPROFILE 'verifyai-pg\data16' }
$pgCtl = Join-Path $pgBin 'pg_ctl.exe'
$logFile = Join-Path (Split-Path $pgData -Parent) 'server.log'

if (-not (Test-Path $pgCtl)) { throw "pg_ctl.exe not found in '$pgBin'. Set VERIFYAI_PG_BIN." }
if (-not (Test-Path (Join-Path $pgData 'PG_VERSION'))) { throw "No PostgreSQL data directory at '$pgData'. Set VERIFYAI_PG_DATA." }

switch ($Command) {
  'status' { & $pgCtl -D $pgData status }
  'stop' { & $pgCtl -D $pgData -m fast stop }
  'start' {
    & $pgCtl -D $pgData status *> $null
    if ($LASTEXITCODE -eq 0) { Write-Output 'PostgreSQL is already running.'; break }
    Start-Process -FilePath $pgCtl -ArgumentList "-D `"$pgData`" -l `"$logFile`" start" -WindowStyle Hidden
    foreach ($i in 1..30) {
      & (Join-Path $pgBin 'pg_isready.exe') -h localhost -p 5432 *> $null
      if ($LASTEXITCODE -eq 0) { Write-Output 'PostgreSQL is accepting connections on localhost:5432.'; return }
      Start-Sleep -Milliseconds 500
    }
    throw "PostgreSQL did not become ready. See $logFile"
  }
}
