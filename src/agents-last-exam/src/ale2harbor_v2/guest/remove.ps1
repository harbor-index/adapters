# Best-effort cleanup of a scratch file or directory.
param([Parameter(Mandatory = $true)][string]$Path)
Remove-Item -LiteralPath $Path -Recurse -Force -ErrorAction SilentlyContinue
