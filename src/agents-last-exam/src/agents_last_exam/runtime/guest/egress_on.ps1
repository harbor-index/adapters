# Restricts the VM's outbound traffic to what the egress proxy lets through.
#
# The proxy (egress_proxy.py) runs as a copy of the image's base Python with its
# own name, the only program the firewall lets out. Everything changed is saved
# to state.json first, so egress_off.ps1 can put it back even after a half-done start.
param(
    [Parameter(Mandatory = $true)][string]$EgressDir,
    [Parameter(Mandatory = $true)][int]$Port,
    [Parameter(Mandatory = $true)][string]$GuestPython,
    [Parameter(Mandatory = $true)][string]$Log
)
$ErrorActionPreference = 'Stop'
$dir = $EgressDir; $state = Join-Path $dir 'state.json'
if (Test-Path -LiteralPath $state) { throw "egress restriction already active ($state)" }
$pyHome = & $GuestPython -I -c "import sys; print(sys.base_prefix)"
if ($LASTEXITCODE -or -not $pyHome) { throw "Could not locate the guest's Python installation" }
$exe = Join-Path $pyHome 'harbor-egress.exe'
Copy-Item -LiteralPath (Join-Path $pyHome 'python.exe') -Destination $exe -Force
$dns = (Get-DnsClientServerAddress -AddressFamily IPv4 | Where-Object ServerAddresses | ForEach-Object ServerAddresses | Select-Object -Unique) -join ','
if (-not $dns) { throw 'no IPv4 DNS server configured' }
$inet = Get-ItemProperty 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Internet Settings'
$allow = @(Get-NetFirewallRule -Direction Outbound -Enabled True -Action Allow)
@{
  profiles = @(Get-NetFirewallProfile | ForEach-Object { @{ name = $_.Name; outbound = [string]$_.DefaultOutboundAction } })
  rules = @($allow | ForEach-Object Name)
  inet = @{ ProxyEnable = $inet.ProxyEnable; ProxyServer = $inet.ProxyServer; ProxyOverride = $inet.ProxyOverride }
} | ConvertTo-Json -Depth 4 | Set-Content -LiteralPath $state -Encoding UTF8
$p = Start-Process -FilePath $exe -WindowStyle Hidden -PassThru -WorkingDirectory $dir -ArgumentList `
    '-I', (Join-Path $dir 'egress_proxy.py'), '--policy', (Join-Path $dir 'policy.json'), '--port', $port, '--log', $Log, '--dns', $dns
[IO.File]::WriteAllText((Join-Path $dir 'pid'), [string]$p.Id)
$deadline = (Get-Date).AddSeconds(20)
while (-not (Get-NetTCPConnection -LocalPort $port -State Listen -ErrorAction SilentlyContinue)) {
  if ($p.HasExited -or (Get-Date) -gt $deadline) { throw "egress proxy did not start listening on $port" }
  Start-Sleep -Milliseconds 300
}
New-NetFirewallRule -Name 'harbor-egress' -DisplayName 'harbor egress proxy' -Direction Outbound -Action Allow -Program $exe | Out-Null
# Echo replies only: the cloud's health check pings the VM and takes it off the
# network when they go unanswered. Nothing can be sent out with them.
New-NetFirewallRule -Name 'harbor-egress-icmp' -DisplayName 'harbor egress ping replies' -Direction Outbound -Action Allow -Protocol ICMPv4 -IcmpType 0 | Out-Null
$key = 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Internet Settings'
Set-ItemProperty $key ProxyEnable 1
Set-ItemProperty $key ProxyServer "127.0.0.1:$port"
Set-ItemProperty $key ProxyOverride '<local>;localhost;127.0.0.1'

Add-Type -Namespace Egress -Name WinInet -MemberDefinition '[DllImport("wininet.dll")] public static extern bool InternetSetOption(System.IntPtr h, int o, System.IntPtr b, int l);'
[void][Egress.WinInet]::InternetSetOption([IntPtr]::Zero, 39, [IntPtr]::Zero, 0)
[void][Egress.WinInet]::InternetSetOption([IntPtr]::Zero, 37, [IntPtr]::Zero, 0)

& netsh.exe winhttp set proxy proxy-server="127.0.0.1:$port" bypass-list="<local>;localhost;127.0.0.1" | Out-Null
if ($LASTEXITCODE) { throw "netsh winhttp set proxy exited $LASTEXITCODE" }
Set-NetFirewallProfile -All -DefaultOutboundAction Block
# All of them in one go, as the rule objects listed above. Disabling one name at a time
# looks every name up in the rule store again; on an image with many rules the script
# did not finish within its time limit. An error on one rule does not stop the rest: an
# application that updates itself replaces its firewall rules (the image's Copilot does,
# minutes after boot), so a rule listed above can be gone by now.
# A rule such an update creates after the list was taken stays enabled; this script does
# not look for those.
$allow | Disable-NetFirewallRule -ErrorAction SilentlyContinue
'on'
