# The runner claims 'launched' atomically. A duplicate request is harmless.
param([Parameter(Mandatory = $true)][string]$JobDir, [Parameter(Mandatory = $true)][string]$Runner)
$ErrorActionPreference = 'Stop'
$launched = Join-Path $JobDir 'launched'
if (Test-Path -LiteralPath $launched) { return }
$p = Start-Process -FilePath powershell.exe -WindowStyle Hidden -PassThru -ArgumentList `
    '-NoProfile', '-NonInteractive', '-ExecutionPolicy', 'Bypass', '-File', $Runner, '-JobDir', $JobDir
$deadline = [DateTime]::UtcNow.AddSeconds(30)
while (-not (Test-Path -LiteralPath $launched)) {
    if ($p.HasExited -or [DateTime]::UtcNow -ge $deadline) {
        if (-not (Test-Path -LiteralPath $launched)) {
            [IO.File]::WriteAllText((Join-Path $JobDir 'cancel'), '')
            throw 'Runner failed to start'
        }
        break
    }
    Start-Sleep -Milliseconds 100
}
