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
# Publish the runner identity before executing anything; no lock is held at completion.
param([Parameter(Mandatory = $true)][string]$JobDir)
$ErrorActionPreference = 'Stop'
$utf8 = New-Object Text.UTF8Encoding $false
$self = [Diagnostics.Process]::GetCurrentProcess()
$identity = @{ id = $PID; ticks = $self.StartTime.ToUniversalTime().Ticks }
$ticket = Join-Path $JobDir "launch-$PID"
$launched = Join-Path $JobDir 'launched'
[IO.File]::WriteAllText($ticket, ($identity | ConvertTo-Json -Compress), $utf8)
try {
    # Same volume, no overwrite. Only the winning runner can start a command.
    [IO.File]::Move($ticket, $launched)
} catch [IO.IOException] {
    if (Test-Path -LiteralPath $launched) { exit 0 }
    throw
}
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
$stage = 'loading job'
try {
    if (Test-Path -LiteralPath (Join-Path $JobDir 'cancel')) { throw 'Cancelled' }
    [IO.File]::WriteAllBytes($inPath, [byte[]]@())
    # The launch envelope can contain API keys. Delete it before starting the CLI.
    $jobPath = Join-Path $JobDir 'job.json'
    try {
        $job = [IO.File]::ReadAllText($jobPath, $utf8) | ConvertFrom-Json
    } finally {
        Remove-Item -LiteralPath $jobPath -Force
    }
    $stage = 'preparing command'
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
    $stage = 'executing command'
    $proc = [Diagnostics.Process]::Start($psi)
    $proc.WaitForExit()
    $stage = 'reading output'
    $result = [ordered]@{
        return_code = [int]$proc.ExitCode
        stdout = Read-Output $outPath
        stderr = Read-Output $errPath
    }
} catch {
    # Conversion errors can include the entire command envelope, including credentials.
    $message = "$stage failed ($($_.Exception.GetType().Name))"
    $result = [ordered]@{ return_code = -1; stdout = ''; stderr = ''; runner_error = $message }
}
[IO.File]::WriteAllText((Join-Path $JobDir 'result.json'), ($result | ConvertTo-Json -Compress), $utf8)
[IO.File]::WriteAllText((Join-Path $JobDir 'done'), '', $utf8)
