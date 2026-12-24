# `sha256<TAB>size<TAB>relative path` per file under $Path (a file lists
# itself with an empty relative path). Written UTF-8 to $Out; exit 3 if missing.
# A file SolidWorks still has open cannot be hashed. Skip it and record the
# path in <Out>.skipped.txt, so one locked model does not drop the agent logs
# that harbor is collecting in the same pass.
param([Parameter(Mandatory = $true)][string]$Path, [Parameter(Mandatory = $true)][string]$Out)
$ErrorActionPreference = 'Stop'
if (-not (Test-Path -LiteralPath $Path)) { exit 3 }
$item = Get-Item -LiteralPath $Path -Force
$lines = New-Object Collections.Generic.List[string]
$skipped = New-Object Collections.Generic.List[string]
function Add-Hashed($file, $rel) {
    try {
        $h = (Get-FileHash -LiteralPath $file.FullName -Algorithm SHA256).Hash.ToLower()
        $lines.Add("$h`t$($file.Length)`t$rel")
    } catch {
        $skipped.Add("$rel`t$($_.Exception.Message)")
    }
}
if ($item.PSIsContainer) {
    $root = $item.FullName.TrimEnd('\') + '\'
    foreach ($f in Get-ChildItem -LiteralPath $item.FullName -Recurse -File -Force) {
        Add-Hashed $f $f.FullName.Substring($root.Length)
    }
} else {
    Add-Hashed $item ''
}
[IO.File]::WriteAllText($Out, ($lines -join "`n"), (New-Object Text.UTF8Encoding $false))
if ($skipped.Count -gt 0) {
    [IO.File]::WriteAllText($Out + '.skipped.txt', ($skipped -join "`n"), (New-Object Text.UTF8Encoding $false))
}
