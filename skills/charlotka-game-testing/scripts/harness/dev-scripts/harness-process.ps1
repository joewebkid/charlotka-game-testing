# Retain the process handle returned by creation; never rediscover a child by PID.
function Start-HarnessProcess {
    param(
        [Parameter(Mandatory)][string]$FilePath,
        [string[]]$ArgumentList = @(),
        [Parameter(Mandatory)][string]$WorkingDirectory,
        [Parameter(Mandatory)][string]$StandardOutput,
        [Parameter(Mandatory)][string]$StandardError
    )
    $output = $null
    $errorOutput = $null
    $process = $null
    try {
        # No managed buffering: callers inspect errors while the child is still running.
        $output = [IO.FileStream]::new($StandardOutput, [IO.FileMode]::Create, [IO.FileAccess]::Write,
            [IO.FileShare]::Read, 1, [IO.FileOptions]::Asynchronous)
        $errorOutput = [IO.FileStream]::new($StandardError, [IO.FileMode]::Create, [IO.FileAccess]::Write,
            [IO.FileShare]::Read, 1, [IO.FileOptions]::Asynchronous)
        $info = New-Object Diagnostics.ProcessStartInfo
        $info.FileName = $FilePath
        $info.Arguments = [string]::Join(' ', $ArgumentList)
        $info.WorkingDirectory = $WorkingDirectory
        $info.UseShellExecute = $false
        $info.CreateNoWindow = $true
        $info.WindowStyle = [Diagnostics.ProcessWindowStyle]::Hidden
        $info.RedirectStandardOutput = $true
        $info.RedirectStandardError = $true
        $process = [Diagnostics.Process]::Start($info)
        return [pscustomobject]@{
            Process = $process
            Output = $output
            ErrorOutput = $errorOutput
            OutputTask = $process.StandardOutput.BaseStream.CopyToAsync($output)
            ErrorTask = $process.StandardError.BaseStream.CopyToAsync($errorOutput)
        }
    } catch {
        try {
            if ($process) {
                if (!$process.HasExited) { $process.Kill() }
                $null = $process.WaitForExit(5000)
            }
        } finally {
            if ($process) { $process.Dispose() }
            if ($output) { $output.Dispose() }
            if ($errorOutput) { $errorOutput.Dispose() }
        }
        throw
    }
}

function Wait-HarnessOutput {
    param([Parameter(Mandatory)]$Run)
    if (!$Run.Process.HasExited) { throw 'Cannot finish output while the owned child is still running' }
    [Threading.Tasks.Task[]]$tasks = @($Run.OutputTask, $Run.ErrorTask)
    if (![Threading.Tasks.Task]::WaitAll($tasks, 5000)) { throw 'Child output did not drain within 5 seconds' }
    $Run.Output.Flush()
    $Run.ErrorOutput.Flush()
}

function Stop-HarnessProcess {
    param([Parameter(Mandatory)]$Run)
    try {
        if (!$Run.Process.HasExited) {
            try { $Run.Process.Kill() }
            catch { if (!$Run.Process.HasExited) { throw } }
        }
        if (!$Run.Process.WaitForExit(5000)) { throw 'Owned child did not exit within 5 seconds' }
        Wait-HarnessOutput $Run
    } finally {
        $Run.Process.StandardOutput.Dispose()
        $Run.Process.StandardError.Dispose()
        $Run.Output.Dispose()
        $Run.ErrorOutput.Dispose()
        $Run.Process.Dispose()
    }
}
