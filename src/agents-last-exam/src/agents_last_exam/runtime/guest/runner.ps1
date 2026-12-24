# Runs one job: job.json = {"cmd", "env", "cwd"}.
#
# An outer `cmd /v:on` opens the redirect files and starts the inner
# `cmd.exe /d /s /c "<cmd>"`. The command reaches the inner cmd through the
# delayed expansion of HARBOR_EXEC_CMD, which is substituted after the outer
# line is parsed, so its quotes, `&`, `>` and `%I` are never interpreted
# by the outer cmd. Output goes to files rather than pipes so a GUI program the
# command leaves running (Chrome via `start`) cannot hold the job open; they
# are read with sharing so such a program keeping them open does not block.
# The outer process comes from Process.Start, which keeps the CreateProcess
# handle, so the exit code of an instantly exiting command is not lost.
# `lock` makes a duplicate launch a no-op.
param([Parameter(Mandatory = $true)][string]$JobDir)
$ErrorActionPreference = 'Stop'
try {
    $lock = [IO.File]::Open((Join-Path $JobDir 'lock'), 'CreateNew', 'Write', 'None')
} catch {
    exit 0
}
$utf8 = New-Object Text.UTF8Encoding $false
$oem = [Text.Encoding]::GetEncoding([Globalization.CultureInfo]::CurrentCulture.TextInfo.OEMCodePage)
$inPath = Join-Path $JobDir 'stdin.bin'
$outPath = Join-Path $JobDir 'stdout.bin'
$errPath = Join-Path $JobDir 'stderr.bin'
function Read-Output([string]$path) {
    # Opened by the outer cmd before the command starts; absent means it never ran.
    $fs = New-Object IO.FileStream($path, 'Open', 'Read', 'ReadWrite')
    try {
        $ms = New-Object IO.MemoryStream
        $fs.CopyTo($ms)
        return $oem.GetString($ms.ToArray())
    } finally {
        $fs.Dispose()
    }
}
[IO.File]::WriteAllBytes($inPath, [byte[]]@())
try {
    # The launch envelope can contain API keys. Delete it before starting the CLI.
    $jobPath = Join-Path $JobDir 'job.json'
    try {
        $job = [IO.File]::ReadAllText($jobPath, $utf8) | ConvertFrom-Json
    } finally {
        Remove-Item -LiteralPath $jobPath -Force -ErrorAction SilentlyContinue
    }
    if ($job.env) {
        foreach ($p in $job.env.PSObject.Properties) {
            [Environment]::SetEnvironmentVariable($p.Name, [string]$p.Value, 'Process')
        }
    }
    [Environment]::SetEnvironmentVariable('HARBOR_EXEC_CMD', [string]$job.cmd, 'Process')
    $cmdExe = "$env:SystemRoot\System32\cmd.exe"
    $psi = New-Object Diagnostics.ProcessStartInfo
    $psi.FileName = $cmdExe
    $psi.Arguments = '/d /v:on /s /c ""' + $cmdExe + '" /d /s /c "!HARBOR_EXEC_CMD!" <"' + $inPath +
        '" 1>"' + $outPath + '" 2>"' + $errPath + '""'
    $psi.WorkingDirectory = if ($job.cwd) { $job.cwd } else { $env:SystemDrive + '\' }
    $psi.UseShellExecute = $false
    $psi.CreateNoWindow = $true
    $proc = [Diagnostics.Process]::Start($psi)
    [IO.File]::WriteAllText((Join-Path $JobDir 'pid'), [string]$proc.Id, $utf8)
    $proc.WaitForExit()
    $result = [ordered]@{
        return_code = [int]$proc.ExitCode
        stdout = Read-Output $outPath
        stderr = Read-Output $errPath
    }
} catch {
    $result = [ordered]@{ return_code = -1; stdout = ''; stderr = ''; runner_error = $_.ToString() }
}
[IO.File]::WriteAllText((Join-Path $JobDir 'result.json'), ($result | ConvertTo-Json -Compress), $utf8)
[IO.File]::WriteAllText((Join-Path $JobDir 'done'), '', $utf8)
