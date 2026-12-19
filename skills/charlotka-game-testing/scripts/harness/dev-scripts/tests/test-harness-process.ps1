$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot '../harness-process.ps1')
$work = Join-Path ([IO.Path]::GetTempPath()) ('superduper-process-test-' + [Guid]::NewGuid().ToString('N'))
$null = New-Item -ItemType Directory -Path $work
$childExe = (Get-Process -Id $PID).Path
foreach ($name in @('regression-sweep.ps1', 'test-save-state.ps1')) {
    $path = (Resolve-Path -LiteralPath (Join-Path $PSScriptRoot "../$name")).Path
    $tokens = $null
    $parseErrors = $null
    $null = [Management.Automation.Language.Parser]::ParseFile($path, [ref]$tokens, [ref]$parseErrors)
    if ($parseErrors.Count) { throw "Consumer parse errors: $name" }
    $source = [IO.File]::ReadAllText($path)
    if ($source -notmatch 'Start-HarnessProcess' -or $source -notmatch 'Stop-HarnessProcess' -or
        $source -match 'Stop-Process|Get-Process') { throw "Unsafe consumer cleanup: $name" }
    if ($name -eq 'regression-sweep.ps1' -and
        $source -notmatch 'function Write-Reason\(\$Run[^}]*Wait-HarnessOutput \$Run') {
        throw 'Exited-child reason reads are not synchronized with output completion'
    }
}
'PASS: both consumers parse and use owned-process entrypoints (static check)'

function New-TestChild([string]$Name, [string]$Code) {
    Start-HarnessProcess -FilePath $childExe -WorkingDirectory $work `
        -ArgumentList @('-NoProfile', '-NonInteractive', '-Command', $Code) `
        -StandardOutput (Join-Path $work ($Name + '.out')) -StandardError (Join-Path $work ($Name + '.err'))
}
function Assert-Ready([string]$Marker) {
    $clock = [Diagnostics.Stopwatch]::StartNew()
    while (!(Test-Path -LiteralPath $Marker) -and $clock.Elapsed.TotalSeconds -lt 15) {
        Start-Sleep -Milliseconds 25
    }
    if (!(Test-Path -LiteralPath $Marker)) { throw 'Child readiness marker missing' }
}

$first = $null
$second = $null
try {
    $marker = Join-Path $work 'first.ready'
    $first = New-TestChild 'first' ("[Console]::Out.Write('owned-out'); [Console]::Out.Flush(); " +
        "[Console]::Error.Write('owned-err'); [Console]::Error.Flush(); [IO.File]::WriteAllText('$marker','ready'); Start-Sleep 30")
    Assert-Ready $marker
    $clock = [Diagnostics.Stopwatch]::StartNew()
    while (((Get-Item -LiteralPath (Join-Path $work 'first.out')).Length -lt 9 -or
            (Get-Item -LiteralPath (Join-Path $work 'first.err')).Length -lt 9) -and
           $clock.Elapsed.TotalSeconds -lt 5) { Start-Sleep -Milliseconds 25 }
    if ((Get-Item -LiteralPath (Join-Path $work 'first.out')).Length -ne 9 -or
        (Get-Item -LiteralPath (Join-Path $work 'first.err')).Length -ne 9) { throw 'Live output is buffered' }
    $handleField = [Diagnostics.Process].GetField('haveProcessHandle', [Reflection.BindingFlags]'Instance,NonPublic')
    if ($handleField -and !$handleField.GetValue($first.Process)) { throw 'Creation did not retain the native handle' }
    if ($first.Process.Handle -eq [IntPtr]::Zero) { throw 'Native handle missing' }
    $marker2 = Join-Path $work 'second.ready'
    $second = New-TestChild 'second' ("[IO.File]::WriteAllText('$marker2','ready'); Start-Sleep 30")
    Assert-Ready $marker2
    Stop-HarnessProcess $first
    $first = $null
    if ($second.Process.HasExited) { throw 'Stopping the first child stopped another same-executable child' }
    if ([IO.File]::ReadAllText((Join-Path $work 'first.out')) -ne 'owned-out' -or
        [IO.File]::ReadAllText((Join-Path $work 'first.err')) -ne 'owned-err') { throw 'Owned child output lost' }
    Stop-HarnessProcess $second
    $second = $null
    'PASS: retained handle, independent same-executable child, stdout/stderr drain'

    $first = New-TestChild 'completed' "[Console]::Out.Write(('x' * 262144)); [Console]::Error.Write(('e' * 131072)); exit 0"
    if (!$first.Process.WaitForExit(5000)) { throw 'Completed child blocked on output' }
    Wait-HarnessOutput $first
    if ((Get-Item -LiteralPath (Join-Path $work 'completed.out')).Length -ne 262144 -or
        (Get-Item -LiteralPath (Join-Path $work 'completed.err')).Length -ne 131072) { throw 'Exited output not drained before stop' }
    Stop-HarnessProcess $first
    $first = $null
    if ((Get-Item -LiteralPath (Join-Path $work 'completed.out')).Length -ne 262144 -or
        (Get-Item -LiteralPath (Join-Path $work 'completed.err')).Length -ne 131072) { throw 'Completed output truncated' }
    'PASS: already-exited child and pipe-sized output without deadlock'

    $threw = $false
    try {
        $first = Start-HarnessProcess -FilePath (Join-Path $work 'missing.exe') -WorkingDirectory $work `
            -StandardOutput (Join-Path $work 'failed.out') -StandardError (Join-Path $work 'failed.err')
    } catch { $threw = $true }
    if (!$threw) { throw 'Missing executable was accepted' }
    foreach ($name in @('failed.out', 'failed.err')) {
        $stream = [IO.File]::Open((Join-Path $work $name), [IO.FileMode]::Open, [IO.FileAccess]::ReadWrite, [IO.FileShare]::None)
        $stream.Dispose()
    }
    'PASS: launch failure releases both log files'
    "Evidence=$work"
} finally {
    if ($first) { Stop-HarnessProcess $first }
    if ($second) { Stop-HarnessProcess $second }
}
