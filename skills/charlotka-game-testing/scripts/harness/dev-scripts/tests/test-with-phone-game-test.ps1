# Pure mock check: no ADB device is contacted.
$ErrorActionPreference = 'Stop'
$wrapper = Join-Path (Split-Path -Parent $PSScriptRoot) 'with-phone-game-test.ps1'
$global:PhoneCalls = [System.Collections.Generic.List[string]]::new()
$global:PhoneRunning = $false
$global:PhoneIgnoreStop = $false
$global:PhoneDeviceState = 'device'
$global:PhoneWakefulness = 'Awake'
$global:PhoneDeviceLocked = $false
$global:PhoneForeground = 'org.superduper'
$global:PhoneFocusedWindow = 'com.mi.android.globallauncher/com.miui.home.launcher.Launcher'
$global:PhoneActivityFormat = 'topResumedActivity='
$global:PhoneTestRan = $false
$global:PhoneReports = @()
$testDir = Join-Path ([IO.Path]::GetTempPath()) "superduper-phone-wrapper-$([guid]::NewGuid())"
New-Item -ItemType Directory -Path $testDir | Out-Null

function global:MockPhoneAdb {
    $call = @($args)
    $global:PhoneCalls.Add(($call -join ' '))
    if ($call[0] -ne '-s' -or $call[1] -ne 'mock-serial') { throw 'Wrong device selected' }
    $global:LASTEXITCODE = 0
    if ($call[2] -eq 'get-state') { return $global:PhoneDeviceState }
    if ($call[2] -eq 'pull') {
        [IO.File]::WriteAllText($call[4], '{"kind":"guest-fatal-error"}')
        return
    }
    if ($call[2] -ne 'shell') { throw 'Unexpected ADB call' }
    if ($call[3] -eq 'cmd' -and $call[4] -eq 'package') {
        return @('priority=0 preferredOrder=0 match=0x108000 specificIndex=-1 isDefault=true', 'com.mi.android.globallauncher/com.miui.home.launcher.Launcher')
    }
    if ($call[3] -eq 'dumpsys' -and $call[4] -eq 'window') {
        return "  mCurrentFocus=Window{123 u0 $global:PhoneFocusedWindow}"
    }
    if ($call[3] -eq 'dumpsys' -and $call[4] -eq 'power') {
        return "  mWakefulness=$global:PhoneWakefulness"
    }
    if ($call[3] -eq 'dumpsys' -and $call[4] -eq 'trust') {
        $locked = if ($global:PhoneDeviceLocked) { 1 } else { 0 }
        return "  User (id=0) (current): trusted=0, deviceLocked=$locked"
    }
    if ($call[3] -eq 'dumpsys' -and $call[4] -eq 'activity') {
        return "    $($global:PhoneActivityFormat)ActivityRecord{123 u0 $global:PhoneForeground/.Main t1}"
    }
    if ($call[3] -eq 'find') { return $global:PhoneReports }
    if ($call[3] -eq 'test' -and $call[4] -eq '-d' -and
        $call[5] -eq '/sdcard/Android/data/org.superduper/files') { return }
    if ($call[3] -eq 'am' -and $call[4] -eq 'force-stop') {
        if (-not $global:PhoneIgnoreStop) { $global:PhoneRunning = $false }
        return
    }
    if ($call[3] -eq 'ps' -and $call[4] -eq '-A') {
        if ($global:PhoneRunning) { return @('NAME', 'org.superduper:game') }
        return 'NAME'
    }
    throw 'Unexpected ADB shell command'
}

try {
    $global:PhoneRunning = $true
    $result = & $wrapper -Serial 'mock-serial' -AdbExe MockPhoneAdb -Test {
        if ($AdbExe -ne 'MockPhoneAdb' -or $Serial -ne 'mock-serial') {
            throw 'Test block cannot use the selected device'
        }
        $global:PhoneTestRan = $true
    }
    if (-not $global:PhoneTestRan -or $global:PhoneRunning -or $result -notmatch 'Verified stopped') {
        throw 'Successful test did not verify cleanup'
    }

    $global:PhoneRunning = $true
    & $wrapper -Serial 'mock-serial' -AdbExe MockPhoneAdb -Test {
        Assert-PhoneGameForeground
    } | Out-Null
    $global:PhoneActivityFormat = 'ResumedActivity: '
    $global:PhoneRunning = $true
    & $wrapper -Serial 'mock-serial' -AdbExe MockPhoneAdb -Test {
        Assert-PhoneGameForeground
    } | Out-Null
    $global:PhoneForeground = 'app.revanced.android.youtube'
    $global:PhoneRunning = $true
    try {
        & $wrapper -Serial 'mock-serial' -AdbExe MockPhoneAdb -Test {
            Assert-PhoneGameForeground
        }
        throw 'Expected foreign-foreground failure was lost'
    } catch {
        if ($_.Exception.Message -notmatch 'game evidence is invalid') { throw }
    }
    if ($global:PhoneRunning) { throw 'Foreign-foreground test left the app running' }
    $global:PhoneForeground = 'org.superduper'

    $oldReport = '/sdcard/Android/data/org.superduper/files/superduper_diagnostics/guest-failure-old.json'
    $newReport = '/sdcard/Android/data/org.superduper/files/superduper_diagnostics/guest-failure-new.json'
    $global:PhoneReports = @($oldReport)
    $global:PhoneRunning = $true
    $result = & $wrapper -Serial 'mock-serial' -AdbExe MockPhoneAdb -ArtifactDir $testDir -Test {
        $global:PhoneReports = @($oldReport, $newReport)
    }
    if ($global:PhoneRunning -or ($result | Out-String) -notmatch 'Captured guest failure' -or
        -not (Test-Path -LiteralPath (Join-Path $testDir 'guest-failure-new.json')) -or
        (Test-Path -LiteralPath (Join-Path $testDir 'guest-failure-old.json')) -or
        @($global:PhoneCalls | Where-Object { $_ -match ' pull ' }).Count -ne 1) {
        throw 'New guest-failure report was not captured exactly once'
    }

    $failedReport = '/sdcard/Android/data/org.superduper/files/superduper_diagnostics/guest-failure-on-error.json'
    $global:PhoneRunning = $true
    try {
        & $wrapper -Serial 'mock-serial' -AdbExe MockPhoneAdb -ArtifactDir $testDir -Test {
            $global:PhoneReports = @($oldReport, $newReport, $failedReport)
            throw 'scenario failed'
        }
        throw 'Expected scenario failure was lost'
    } catch {
        if ($_.Exception.Message -ne 'scenario failed') { throw }
    }
    if ($global:PhoneRunning -or -not (Test-Path -LiteralPath (Join-Path $testDir 'guest-failure-on-error.json'))) {
        throw 'Failed test did not capture its guest-failure report and stop the app'
    }

    $global:PhoneRunning = $true
    try {
        & $wrapper -Serial 'mock-serial' -AdbExe MockPhoneAdb -Test { throw 'scenario failed' }
        throw 'Expected scenario failure was lost'
    } catch {
        if ($_.Exception.Message -ne 'scenario failed') { throw }
    }
    if ($global:PhoneRunning) { throw 'Failed test left the app running' }

    $global:PhoneWakefulness = 'Asleep'
    $global:PhoneTestRan = $false
    $global:PhoneCalls.Clear()
    try {
        & $wrapper -Serial 'mock-serial' -AdbExe MockPhoneAdb -Test { $global:PhoneTestRan = $true }
        throw 'Expected sleeping-device preflight failure was lost'
    } catch {
        if ($_.Exception.Message -notmatch 'not awake') { throw }
    }
    if ($global:PhoneTestRan -or ($global:PhoneCalls -match 'force-stop')) {
        throw 'Sleeping-device preflight performed a game action'
    }

    $global:PhoneWakefulness = 'Awake'
    $global:PhoneDeviceLocked = $true
    $global:PhoneTestRan = $false
    $global:PhoneCalls.Clear()
    try {
        & $wrapper -Serial 'mock-serial' -AdbExe MockPhoneAdb -Test { $global:PhoneTestRan = $true }
        throw 'Expected locked-device preflight failure was lost'
    } catch {
        if ($_.Exception.Message -notmatch 'is locked') { throw }
    }
    if ($global:PhoneTestRan -or ($global:PhoneCalls -match 'force-stop')) {
        throw 'Locked-device preflight performed a game action'
    }

    $global:PhoneDeviceLocked = $false
    foreach ($occupied in @('control_center', 'app.revanced.android.youtube/.Main')) {
        $global:PhoneFocusedWindow = $occupied
        $global:PhoneTestRan = $false
        $global:PhoneCalls.Clear()
        try {
            & $wrapper -Serial 'mock-serial' -AdbExe MockPhoneAdb -Test { $global:PhoneTestRan = $true }
            throw 'Expected occupied-phone preflight failure was lost'
        } catch {
            if ($_.Exception.Message -notmatch 'is in use') { throw }
        }
        if ($global:PhoneTestRan -or ($global:PhoneCalls -match 'force-stop')) {
            throw 'Occupied-phone preflight performed a game action'
        }
    }
    $global:PhoneFocusedWindow = 'com.mi.android.globallauncher/com.miui.home.launcher.Launcher'
    $global:PhoneRunning = $true
    try {
        & $wrapper -Serial 'mock-serial' -AdbExe MockPhoneAdb -Test {
            $global:PhoneDeviceLocked = $true
        }
        throw 'Expected locked-device postflight failure was lost'
    } catch {
        if ($_.Exception.Message -notmatch 'locked at test end') { throw }
    }
    if ($global:PhoneRunning) { throw 'Locked-device test left the app running' }
    $global:PhoneDeviceLocked = $false

    $global:PhoneRunning = $true
    try {
        & $wrapper -Serial 'mock-serial' -AdbExe MockPhoneAdb -Test {
            $global:PhoneWakefulness = 'Asleep'
        }
        throw 'Expected sleeping-device postflight failure was lost'
    } catch {
        if ($_.Exception.Message -notmatch 'visual result is invalid') { throw }
    }
    if ($global:PhoneRunning) { throw 'Sleeping-device test left the app running' }
    $global:PhoneWakefulness = 'Awake'

    $global:PhoneRunning = $true
    $global:PhoneIgnoreStop = $true
    try {
        & $wrapper -Serial 'mock-serial' -AdbExe MockPhoneAdb -Test { }
        throw 'Expected cleanup failure was lost'
    } catch {
        if ($_.Exception.Message -notmatch 'still running') { throw }
    }
    $global:PhoneIgnoreStop = $false

    $global:PhoneCalls.Clear()
    $global:PhoneDeviceState = 'offline'
    $global:PhoneTestRan = $false
    try {
        & $wrapper -Serial 'mock-serial' -AdbExe MockPhoneAdb -Test {
            $global:PhoneTestRan = $true
        }
        throw 'Expected preflight failure was lost'
    } catch {
        if ($_.Exception.Message -notmatch 'not ready') { throw }
    }
    if ($global:PhoneTestRan -or ($global:PhoneCalls -match 'force-stop')) {
        throw 'Offline-device test performed an action'
    }
    'Phone test cleanup mock checks passed.'
} finally {
    Remove-Item Function:\MockPhoneAdb -ErrorAction SilentlyContinue
    Remove-Item -LiteralPath (Join-Path $testDir 'guest-failure-new.json') -ErrorAction SilentlyContinue
    Remove-Item -LiteralPath (Join-Path $testDir 'guest-failure-on-error.json') -ErrorAction SilentlyContinue
    Remove-Item -LiteralPath $testDir -ErrorAction SilentlyContinue
    Remove-Variable PhoneCalls,PhoneRunning,PhoneIgnoreStop,PhoneDeviceState,PhoneWakefulness,PhoneDeviceLocked,PhoneForeground,PhoneFocusedWindow,PhoneActivityFormat,PhoneTestRan,PhoneReports -Scope Global -ErrorAction SilentlyContinue
}
