# Run one bounded phone test and leave no Super Duper process behind.
# Optional ArtifactDir captures only guest-failure reports created during this run.
param(
    [Parameter(Mandatory=$true)][ValidateNotNullOrEmpty()][string]$Serial,
    [Parameter(Mandatory=$true)][ValidateNotNullOrEmpty()][string]$AdbExe,
    [Parameter(Mandatory=$true)][scriptblock]$Test,
    [ValidateSet('org.superduper', 'org.superduper.debug')][string]$Package = 'org.superduper',
    [string]$ArtifactDir
)
$ErrorActionPreference = 'Stop'

$state = & $AdbExe -s $Serial get-state 2>&1
if ($LASTEXITCODE -ne 0 -or ($state | Out-String).Trim() -ne 'device') {
    throw "ADB device $Serial is not ready; test was not started."
}
if ($ArtifactDir -and -not (Test-Path -LiteralPath $ArtifactDir -PathType Container)) {
    throw "Artifact directory does not exist: $ArtifactDir"
}
$wakefulness = & $AdbExe -s $Serial shell dumpsys power 2>&1
if ($LASTEXITCODE -ne 0 -or ($wakefulness | Out-String) -notmatch 'mWakefulness=Awake\b') {
    throw "Phone $Serial is not awake; game test was not started."
}
$trust = & $AdbExe -s $Serial shell dumpsys trust 2>&1
if ($LASTEXITCODE -ne 0 -or ($trust | Out-String) -notmatch '\(current\):[^\r\n]*\bdeviceLocked=0\b') {
    throw "Phone $Serial is locked or lock state is unknown; game test was not started."
}
$homeActivity = & $AdbExe -s $Serial shell cmd package resolve-activity --brief -a android.intent.action.MAIN -c android.intent.category.HOME 2>&1
if ($LASTEXITCODE -ne 0 -or ($homeActivity | Out-String) -notmatch '(?m)^([A-Za-z0-9._]+)/[A-Za-z0-9._$]+\s*$') {
    throw "Cannot identify the home screen on $Serial; game test was not started."
}
$homePackage = $Matches[1]
$windows = & $AdbExe -s $Serial shell dumpsys window 2>&1
if ($LASTEXITCODE -ne 0 -or ($windows | Out-String) -notmatch "(?m)^\s*mCurrentFocus=Window\{[^\r\n]*\bu\d+\s+$([regex]::Escape($homePackage))/") {
    throw "Phone $Serial is in use or a system panel is open; game test was not started."
}
$reportsRoot = "/sdcard/Android/data/$package/files"
if ($ArtifactDir) {
    & $AdbExe -s $Serial shell test -d $reportsRoot
    if ($LASTEXITCODE -eq 1) {
        $reportsBefore = @()
    } elseif ($LASTEXITCODE -ne 0) {
        throw 'Could not inspect guest-failure report directory'
    } else {
        $reportsBefore = @(& $AdbExe -s $Serial shell find $reportsRoot -maxdepth 2 -type f -name 'guest-failure-*.json')
        if ($LASTEXITCODE -ne 0) { throw 'Could not list existing guest-failure reports' }
    }
}

# Call at each captured stage so another app's screen cannot count as game evidence.
function Assert-PhoneGameForeground {
    $activities = & $AdbExe -s $Serial shell dumpsys activity activities 2>&1
    if ($LASTEXITCODE -ne 0 -or ($activities | Out-String) -notmatch '(?:topResumedActivity=|ResumedActivity:\s*)ActivityRecord\{[^\r\n]*\bu\d+\s+([A-Za-z0-9._]+)/') {
        throw "Cannot identify the foreground app on $Serial."
    }
    if ($Matches[1] -ne $package) {
        throw "Foreground app is $($Matches[1]), not $package; game evidence is invalid."
    }
}

$screenAwake = $true
try {
    & $Test
} finally {
    & $AdbExe -s $Serial shell am force-stop $package | Out-Null
    if ($LASTEXITCODE -ne 0) {
        throw "Could not force-stop $package on $Serial."
    }
    $state = & $AdbExe -s $Serial get-state 2>&1
    if ($LASTEXITCODE -ne 0 -or ($state | Out-String).Trim() -ne 'device') {
        throw "Cannot verify $package stopped: ADB device $Serial disconnected."
    }
    Start-Sleep -Milliseconds 500
    $processes = & $AdbExe -s $Serial shell ps -A -o NAME 2>&1
    if ($LASTEXITCODE -ne 0) {
        throw "Cannot verify $package stopped: process listing failed on $Serial."
    }
    if ($processes | Where-Object { $_ -match "^$([regex]::Escape($Package))(?::\S+)?\s*$" }) {
        throw "$package is still running on $Serial after force-stop."
    }
    Write-Output "Verified stopped: $package on $Serial"
    if ($ArtifactDir) {
        try {
            $reportsAfter = @(& $AdbExe -s $Serial shell find $reportsRoot -maxdepth 2 -type f -name 'guest-failure-*.json')
            if ($LASTEXITCODE -ne 0) { throw 'Could not list new guest-failure reports' }
            foreach ($report in ($reportsAfter | Where-Object { $_ -and $_ -notin $reportsBefore })) {
                $destination = Join-Path $ArtifactDir ([IO.Path]::GetFileName($report.Trim()))
                if (Test-Path -LiteralPath $destination) { throw "Report already exists: $destination" }
                & $AdbExe -s $Serial pull $report.Trim() $destination | Out-Null
                if ($LASTEXITCODE -ne 0) { throw "Could not copy guest-failure report: $report" }
                $null = Get-Content -LiteralPath $destination -Raw | ConvertFrom-Json
                Write-Output "Captured guest failure: $destination"
            }
        } catch {
            Write-Warning "Guest-failure report collection failed: $_"
        }
    }
    # shortcut: boundary checks cannot detect a sleep-and-wake between screenshots.
    $wakefulness = & $AdbExe -s $Serial shell dumpsys power 2>&1
    $screenAwake = $LASTEXITCODE -eq 0 -and ($wakefulness | Out-String) -match 'mWakefulness=Awake\b'
    $trust = & $AdbExe -s $Serial shell dumpsys trust 2>&1
    $screenUnlocked = $LASTEXITCODE -eq 0 -and ($trust | Out-String) -match '\(current\):[^\r\n]*\bdeviceLocked=0\b'
}
if (-not $screenAwake) {
    throw "Phone $Serial was asleep at test end; visual result is invalid."
}
if (-not $screenUnlocked) {
    throw "Phone $Serial was locked at test end; visual result is invalid."
}
