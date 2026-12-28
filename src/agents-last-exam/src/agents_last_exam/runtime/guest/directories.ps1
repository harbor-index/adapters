# Only short bootstrap paths travel inline. Lists are UTF-8 JSON, never code.
param(
    [Parameter(Mandatory = $true)][ValidateSet('create','empty','remove')][string]$Operation,
    [Parameter(Mandatory = $true, ParameterSetName = 'inline')][string[]]$Dirs,
    [Parameter(Mandatory = $true, ParameterSetName = 'file')][string]$ListPath,
    [Parameter(Mandatory = $true, ParameterSetName = 'file')][string]$Digest
)
$ErrorActionPreference = 'Stop'
if ($PSCmdlet.ParameterSetName -eq 'file') {
    # Validate the exact bytes we will use, before touching ANY target directory.
    $bytes = [IO.File]::ReadAllBytes($ListPath)
    $sha = [Security.Cryptography.SHA256]::Create()
    try { $actual = [BitConverter]::ToString($sha.ComputeHash($bytes)).Replace('-', '') }
    finally { $sha.Dispose() }
    if ($actual -ne $Digest) { throw 'Directory list failed verification' }
    $Dirs = ConvertFrom-Json -InputObject ([Text.Encoding]::UTF8.GetString($bytes))
}
foreach ($d in $Dirs) {
    if ($Operation -eq 'remove') {
        if (Test-Path -LiteralPath $d) { Remove-Item -LiteralPath $d -Recurse -Force }
        continue
    }
    if ($Operation -eq 'empty' -and (Test-Path -LiteralPath $d -PathType Leaf)) {
        Remove-Item -LiteralPath $d -Force
    }
    $null = [IO.Directory]::CreateDirectory($d)
    if ($Operation -eq 'empty') {
        Get-ChildItem -LiteralPath $d -Force | Remove-Item -Recurse -Force
    }
}
