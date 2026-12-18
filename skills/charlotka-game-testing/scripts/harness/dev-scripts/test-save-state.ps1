# Isolated desktop disk-state smoke test. Never use an existing game sandbox.
# Does not approve gameplay, audible audio, or Android compatibility.
param(
    [Parameter(Mandatory=$true)][string]$Ipa,
    [string]$Label = 'game',
    [int]$CaptureDelayMs = 20000,
    [int]$RestoreCaptureDelayMs = -1,
    [int]$TimeoutSeconds = 90,
    [string]$SeedSandbox,
    [string]$InitialState,
    [string]$Exe,
    [switch]$Diagnostic
)
$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot 'harness-process.ps1')
$repo = if ($env:CHARLOTKA_PROJECT_ROOT) {
    (Resolve-Path -LiteralPath $env:CHARLOTKA_PROJECT_ROOT).Path
} else { throw 'Set CHARLOTKA_PROJECT_ROOT to the emulator checkout.' }
if (-not $Exe) { $Exe = Join-Path $repo 'target/debug/superduper.exe' }
$exe = (Resolve-Path -LiteralPath $Exe).Path
$ipaPath = (Resolve-Path -LiteralPath $Ipa).Path
if ($Label -notmatch '^[a-z0-9-]+$') { throw 'Label must use lowercase letters, digits and hyphens' }
if ($TimeoutSeconds -lt 5 -or $TimeoutSeconds -gt 600) { throw 'Timeout out of bounds' }
$runRoot = Join-Path $repo ('artifacts/save-state-' + $Label + '-' + (Get-Date -Format 'yyyyMMdd-HHmmss-fff'))
New-Item -ItemType Directory -Path $runRoot | Out-Null
foreach ($asset in @('superduper_dylibs', 'superduper_fonts')) {
    New-Item -ItemType Junction -Path (Join-Path $runRoot $asset) -Target (Join-Path $repo $asset) | Out-Null
}
Copy-Item -LiteralPath (Join-Path $repo 'superduper_default_options.txt') -Destination $runRoot
if ($SeedSandbox) {
    $seed = (Resolve-Path -LiteralPath $SeedSandbox).Path
    if ((Get-Item -LiteralPath $seed).Name -ne 'superduper_sandbox') { throw 'Seed must be an explicit sandbox directory' }
    Copy-Item -LiteralPath $seed -Destination (Join-Path $runRoot 'superduper_sandbox') -Recurse
}
$state = Join-Path $runRoot 'state.bin'
$report = [ordered]@{
    ipa = $ipaPath; ipa_sha256 = (Get-FileHash -Algorithm SHA256 -LiteralPath $ipaPath).Hash
    engine_sha256 = (Get-FileHash -Algorithm SHA256 -LiteralPath $exe).Hash
    profile = @('--device-family=iphone-3gs', '--preferred-languages=en')
    audio = 'OpenAL null sink; not an audio acceptance test'
    diagnostic = [bool]$Diagnostic; stages = @()
}
if ($InitialState) {
    $InitialState = (Resolve-Path -LiteralPath $InitialState).Path
    $report.initial_state_sha256 = (Get-FileHash -Algorithm SHA256 -LiteralPath $InitialState).Hash
}
$previousAudio = $env:ALSOFT_DRIVERS
$previousFrameRequest = $env:SUPERDUPER_FRAME_CAPTURE_REQUEST
$previousFrameOutput = $env:SUPERDUPER_FRAME_CAPTURE_OUTPUT
$previousPointer = $env:SUPERDUPER_DIAGNOSTIC_POINTER_REQUEST
try {
    $env:ALSOFT_DRIVERS = 'null'
    foreach ($stage in @('capture', 'restore', 'roundtrip')) {
        $inputState = if ($stage -eq 'roundtrip') { Join-Path $runRoot 'recaptured.bin' } else { $state }
        if ($stage -ne 'capture' -and !(Test-Path -LiteralPath $inputState)) { break }
        $output = switch ($stage) {
            'capture' { $state }
            'restore' { Join-Path $runRoot 'recaptured.bin' }
            'roundtrip' { Join-Path $runRoot 'roundtrip.bin' }
        }
        $args = @('"' + $ipaPath + '"', '--no-error-popup') + $report.profile
        $args += '"--capture-save-state=' + $output + '"'
        $delay = if ($stage -ne 'capture' -and $RestoreCaptureDelayMs -ge 0) { $RestoreCaptureDelayMs } else { $CaptureDelayMs }
        $args += '--capture-save-state-delay-ms=' + $delay
        if ($Diagnostic) { $args += '--diagnostic-save-state' }
        if ($stage -ne 'capture') { $args += '"--load-save-state=' + $inputState + '"' }
        elseif ($InitialState) { $args += '"--load-save-state=' + $InitialState + '"' }
        $stderr = Join-Path $runRoot ($stage + '.stderr.log')
        $env:SUPERDUPER_FRAME_CAPTURE_REQUEST = Join-Path $runRoot ($stage + '.frame-request')
        $env:SUPERDUPER_FRAME_CAPTURE_OUTPUT = Join-Path $runRoot ($stage + '.ppm')
        $env:SUPERDUPER_DIAGNOSTIC_POINTER_REQUEST = Join-Path $runRoot 'pointer.json'
        $run = Start-HarnessProcess -FilePath $exe -ArgumentList $args -WorkingDirectory $runRoot `
            -StandardOutput (Join-Path $runRoot ($stage + '.stdout.log')) -StandardError $stderr
        $process = $run.Process
        Write-Output "$stage PID=$($process.Id) evidence=$runRoot"
        $clock = [Diagnostics.Stopwatch]::StartNew()
        $outcome = 'timeout'
        try {
            while ($clock.Elapsed.TotalSeconds -lt $TimeoutSeconds) {
                Start-Sleep -Milliseconds 500
                $process.Refresh()
                if ($process.HasExited) { $outcome = 'exited'; break }
                if (Test-Path -LiteralPath $output) {
                    $outcome = 'snapshot-written'
                    if (!(Test-Path -LiteralPath $env:SUPERDUPER_FRAME_CAPTURE_REQUEST)) {
                        New-Item -ItemType File -Path $env:SUPERDUPER_FRAME_CAPTURE_REQUEST | Out-Null
                    }
                    # Evidence of post-capture rendering, not an exact state thumbnail.
                    Start-Sleep -Seconds 10
                    break
                }
                if ((Test-Path -LiteralPath $stderr) -and (Select-String -LiteralPath $stderr -Pattern 'Save-state capture \d+ (blocked|failed):' -Quiet)) { $outcome = 'blocked-or-failed'; break }
            }
        } finally {
            Stop-HarnessProcess $run
        }
        $report.stages += [ordered]@{ stage=$stage; result=$outcome; seconds=[math]::Round($clock.Elapsed.TotalSeconds, 2); snapshot_bytes=if (Test-Path -LiteralPath $output) {(Get-Item -LiteralPath $output).Length} else {0} }
        Write-Output "$stage result=$outcome"
    }
} finally {
    $env:ALSOFT_DRIVERS = $previousAudio
    $env:SUPERDUPER_FRAME_CAPTURE_REQUEST = $previousFrameRequest
    $env:SUPERDUPER_FRAME_CAPTURE_OUTPUT = $previousFrameOutput
    $env:SUPERDUPER_DIAGNOSTIC_POINTER_REQUEST = $previousPointer
    $report | ConvertTo-Json -Depth 6 | Set-Content -LiteralPath (Join-Path $runRoot 'report.json') -Encoding utf8
}
Write-Output $runRoot
& python (Join-Path $PSScriptRoot 'validate-save-state-run.py') $runRoot
if ($LASTEXITCODE -ne 0) { throw "Save-state roundtrip lacks positive evidence: $runRoot" }
