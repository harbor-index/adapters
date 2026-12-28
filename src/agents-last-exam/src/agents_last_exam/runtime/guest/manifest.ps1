# SHA256<TAB>size<TAB>relative path per file. A single file has an empty
# relative path, an empty directory produces an empty report. Exit 3 if absent.
param([Parameter(Mandatory = $true)][string]$Path, [Parameter(Mandatory = $true)][string]$Out)
$ErrorActionPreference = 'Stop'

function Assert-Plain($entry) {
    if ($entry.Attributes -band [IO.FileAttributes]::ReparsePoint) {
        throw "Refusing reparse point in manifest: $($entry.FullName)"
    }
}

if (-not (Test-Path -LiteralPath $Path)) { exit 3 }
$item = Get-Item -LiteralPath $Path -Force
$parent = if ($item.PSIsContainer) { $item.Parent } else { $item.Directory }
while ($null -ne $parent) {
    Assert-Plain $parent
    $parent = $parent.Parent
}

# Walk explicitly: check each directory before enumerating, including junctions.
$root = $item.FullName.TrimEnd('\', '/') + [IO.Path]::DirectorySeparatorChar
$lines = New-Object Collections.Generic.List[string]
$pending = New-Object Collections.Stack
$pending.Push($item)
while ($pending.Count -gt 0) {
    $entry = $pending.Pop()
    Assert-Plain $entry
    if ($entry -is [IO.DirectoryInfo]) {
        foreach ($child in $entry.EnumerateFileSystemInfos()) {
            $pending.Push($child)
        }
    } else {
        $rel = if ($item.PSIsContainer) { $entry.FullName.Substring($root.Length) } else { '' }
        $hash = (Get-FileHash -LiteralPath $entry.FullName -Algorithm SHA256).Hash.ToLowerInvariant()
        $lines.Add("$hash`t$($entry.Length)`t$rel")
    }
}
[IO.File]::WriteAllText($Out, ($lines -join "`n"), (New-Object Text.UTF8Encoding $false))
