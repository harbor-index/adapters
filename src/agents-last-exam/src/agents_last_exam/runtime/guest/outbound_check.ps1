# Exits 0 when a TCP connection from this VM to $HostName:$Port opens within
# $TimeoutSec; otherwise prints why and exits 1.
param(
    [Parameter(Mandatory = $true)][string]$HostName,
    [Parameter(Mandatory = $true)][int]$Port,
    [int]$TimeoutSec = 10
)
$client = New-Object Net.Sockets.TcpClient
try {
    $pending = $client.BeginConnect($HostName, $Port, $null, $null)
    if (-not $pending.AsyncWaitHandle.WaitOne($TimeoutSec * 1000)) {
        Write-Output "no answer within $TimeoutSec seconds"
        exit 1
    }
    $client.EndConnect($pending)
    exit 0
} catch {
    Write-Output $_.Exception.Message
    exit 1
} finally {
    $client.Close()
}
