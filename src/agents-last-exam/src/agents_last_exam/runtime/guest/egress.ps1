# A loopback proxy only. No changes to the guest's firewall or proxy settings.
param(
    [Parameter(Mandatory = $true)][ValidateSet('Start', 'Stop')][string]$Action,
    [string]$GuestPython,
    [int]$Port,
    [string]$Log
)
$ErrorActionPreference = 'Stop'
$state = Join-Path $PSScriptRoot 'proxy.json'
$scriptPath = Join-Path $PSScriptRoot 'egress_proxy.py'

if ($Action -eq 'Stop') {
    if (-not (Test-Path -LiteralPath $state)) { exit 2 }
    $saved = Get-Content -LiteralPath $state -Raw | ConvertFrom-Json
    $process = Get-Process -Id $saved.id -ErrorAction SilentlyContinue
    if (-not $process) { throw 'Proxy exited before teardown' }
    $cmd = (Get-CimInstance Win32_Process -Filter "ProcessId=$($process.Id)").CommandLine
    if ($process.StartTime.ToFileTimeUtc() -ne $saved.started -or
        -not $cmd -or -not $cmd.Contains($scriptPath)) {
        throw 'Proxy identity changed; refusing to stop another process'
    }
    $process.Kill()
    if (-not $process.WaitForExit(5000)) { throw 'Proxy did not exit' }
    Remove-Item -LiteralPath $state
    exit 0
}

if (Test-Path -LiteralPath $state) { throw 'Proxy already started' }
$arguments = @('-I', '-B', '-S', $scriptPath, '--port', $Port, '--log', $Log)
$process = Start-Process -FilePath $GuestPython -WindowStyle Hidden -PassThru -ArgumentList $arguments
try {
    @{ id = $process.Id; started = $process.StartTime.ToFileTimeUtc() } |
        ConvertTo-Json -Compress | Set-Content -LiteralPath $state -Encoding UTF8
    $deadline = (Get-Date).AddSeconds(20)
    while (-not (Get-NetTCPConnection -State Listen -LocalAddress '127.0.0.1' -LocalPort $Port -OwningProcess $process.Id -ErrorAction SilentlyContinue)) {
        if ($process.HasExited -or (Get-Date) -gt $deadline) { throw 'Proxy did not start listening' }
        Start-Sleep -Milliseconds 250
    }
} catch {
    if (-not $process.HasExited) { $process.Kill() }
    Remove-Item -LiteralPath $state -ErrorAction SilentlyContinue
    throw
}
