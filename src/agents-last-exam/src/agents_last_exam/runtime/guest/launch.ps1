# Starts the runner detached from the cua-server request. Re-sent on transport
# retries; the `launched` marker and the runner's lock keep it single-shot.
param([Parameter(Mandatory = $true)][string]$JobDir, [Parameter(Mandatory = $true)][string]$Runner)
if (Test-Path -LiteralPath (Join-Path $JobDir 'launched')) { exit 0 }
$p = Start-Process -FilePath powershell.exe -WindowStyle Hidden -PassThru -ArgumentList `
    '-NoProfile', '-NonInteractive', '-ExecutionPolicy', 'Bypass', '-File', $Runner, '-JobDir', $JobDir
[IO.File]::WriteAllText((Join-Path $JobDir 'launched'), [string]$p.Id)
