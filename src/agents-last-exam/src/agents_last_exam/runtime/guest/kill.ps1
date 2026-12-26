# Cancel the runner itself and its children. Never act on a reused process ID.
param([Parameter(Mandatory = $true)][string]$JobDir)
$ErrorActionPreference = 'Stop'
if (-not (Test-Path -LiteralPath $JobDir)) { return }
[IO.File]::WriteAllText((Join-Path $JobDir 'cancel'), '')
$launched = Join-Path $JobDir 'launched'
if (-not (Test-Path -LiteralPath $launched)) { return }
$owner = [IO.File]::ReadAllText($launched) | ConvertFrom-Json
$p = Get-Process -Id $owner.id -ErrorAction SilentlyContinue
if ($p -and $p.ProcessName -eq 'powershell' -and $p.StartTime.ToUniversalTime().Ticks -eq $owner.ticks) {
    & taskkill.exe /T /F /PID $p.Id | Out-Null
    if ($LASTEXITCODE -ne 0 -and -not $p.HasExited) { throw 'Could not stop runner' }
}
