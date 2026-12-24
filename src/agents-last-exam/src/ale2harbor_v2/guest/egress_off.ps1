# Lifts the restriction egress_on.ps1 put in place and restores what it saved.
#
# Exit 2: nothing to undo. Otherwise prints one JSON line: what was changed
# while restricted (`tampered`) and which saved firewall rules no longer exist
# (`missing_rules`).
param(
    [Parameter(Mandatory = $true)][string]$EgressDir,
    [Parameter(Mandatory = $true)][string]$Log
)
$ErrorActionPreference = 'Stop'
$dir = $EgressDir; $state = Join-Path $dir 'state.json'
if (-not (Test-Path -LiteralPath $state)) { exit 2 }
$s = Get-Content -LiteralPath $state -Raw | ConvertFrom-Json
$tampered = @()
$pidFile = Join-Path $dir 'pid'
$proxyPid = if (Test-Path -LiteralPath $pidFile) { [int][IO.File]::ReadAllText($pidFile).Trim() } else { 0 }
if (-not ($proxyPid -and (Get-Process -Id $proxyPid -ErrorAction SilentlyContinue))) { $tampered += 'proxy process gone (killed or VM rebooted)' }
foreach ($pr in Get-NetFirewallProfile) { if ([string]$pr.DefaultOutboundAction -ne 'Block') { $tampered += "$($pr.Name) profile outbound is $($pr.DefaultOutboundAction)" } }
$saved = @($s.rules)
$opened = @(Get-NetFirewallRule -Direction Outbound -Enabled True -Action Allow | Where-Object Name -notlike 'harbor-egress*' | ForEach-Object Name)
if ($opened) { $tampered += "outbound allow rules enabled while restricted: $(($opened | Select-Object -First 10) -join ', ')" }
if ($proxyPid) { Stop-Process -Id $proxyPid -Force -ErrorAction SilentlyContinue }
Remove-NetFirewallRule -Name 'harbor-egress*' -ErrorAction SilentlyContinue
foreach ($pr in $s.profiles) { Set-NetFirewallProfile -Name $pr.name -DefaultOutboundAction $pr.outbound }
$restoreErrors = @()
$missingRules = @()
# Rules can disappear when their owning application is updated or removed.
# Restore extant rules individually; never let one stale name skip proxy cleanup.
$currentRules = @(Get-NetFirewallRule)
foreach ($name in $saved) {
  $rule = @($currentRules | Where-Object Name -eq $name)
  if (-not $rule.Count) { $missingRules += $name; continue }
  try { $rule | Enable-NetFirewallRule -ErrorAction Stop }
  catch { $restoreErrors += "rule $name : $($_.Exception.Message)" }
}
$key = 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Internet Settings'
foreach ($n in 'ProxyEnable', 'ProxyServer', 'ProxyOverride') {
  if ($null -eq $s.inet.$n) { Remove-ItemProperty $key $n -ErrorAction SilentlyContinue } else { Set-ItemProperty $key $n $s.inet.$n }
}

Add-Type -Namespace Egress -Name WinInet -MemberDefinition '[DllImport("wininet.dll")] public static extern bool InternetSetOption(System.IntPtr h, int o, System.IntPtr b, int l);'
[void][Egress.WinInet]::InternetSetOption([IntPtr]::Zero, 39, [IntPtr]::Zero, 0)
[void][Egress.WinInet]::InternetSetOption([IntPtr]::Zero, 37, [IntPtr]::Zero, 0)

& netsh.exe winhttp reset proxy | Out-Null
if ($LASTEXITCODE) { throw "netsh winhttp reset proxy exited $LASTEXITCODE" }
if ($restoreErrors.Count) { throw "firewall restore failed after proxy cleanup: $($restoreErrors -join '; ')" }
Remove-Item -LiteralPath $state, $pidFile -Force -ErrorAction SilentlyContinue
$line = @{ time = (Get-Date -Format 'yyyy-MM-ddTHH:mm:sszzz'); event = 'lifted'; tampered = @($tampered); missing_rules = @($missingRules) } | ConvertTo-Json -Compress
Add-Content -LiteralPath $Log -Value $line -Encoding UTF8
$line
