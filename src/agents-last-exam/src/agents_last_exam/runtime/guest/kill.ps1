# Ends a job's whole process tree, if it got as far as recording a pid.
param([Parameter(Mandatory = $true)][string]$JobDir)
$pidFile = Join-Path $JobDir 'pid'
if (Test-Path -LiteralPath $pidFile) { & taskkill.exe /T /F /PID ([IO.File]::ReadAllText($pidFile).Trim()) | Out-Null }
