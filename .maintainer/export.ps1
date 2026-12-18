param([Parameter(Mandatory)][string]$Project, [switch]$PreservePackaged)
$ErrorActionPreference = 'Stop'
$sourceRoot = (Resolve-Path -LiteralPath $Project).Path
$packageRoot = Split-Path -Parent $PSScriptRoot
$skillRoot = Join-Path $packageRoot 'skills/charlotka-game-testing'
$snapshot = Join-Path $skillRoot 'scripts/harness'
$files = @(
 'dev-scripts/game-test.py', 'dev-scripts/run-clickmap.py',
 'dev-scripts/discover-ui.py', 'dev-scripts/ui-vision.py',
 'dev-scripts/windows-ocr.ps1', 'dev-scripts/check-game-testing.py',
 'dev-scripts/clickmap.ps1', 'dev-scripts/harness-process.ps1',
 'dev-scripts/regression-sweep.ps1', 'dev-scripts/regression-sweep-known-bad.txt',
 'dev-scripts/app-library-audit.py', 'dev-scripts/test-save-state.ps1',
 'dev-scripts/validate-save-state-run.py',
 'dev-scripts/with-phone-game-test.ps1', 'dev-scripts/capture-gof1-pair.py',
 'dev-scripts/performance_ab.py', 'dev-scripts/test_performance_ab.py',
 'dev-scripts/compare-runtime-logs.py',
 'dev-scripts/tests/test_game_test.py', 'dev-scripts/tests/test_game_test_panel.py',
 'dev-scripts/tests/test_run_clickmap.py', 'dev-scripts/tests/test_ui_discovery.py',
 'dev-scripts/tests/test_app_library_audit.py', 'dev-scripts/tests/test_validate_save_state_run.py',
 'dev-scripts/tests/test_capture_gof1_pair.py', 'dev-scripts/tests/test_compare_runtime_logs.py',
 'dev-scripts/tests/test-with-phone-game-test.ps1', 'dev-scripts/tests/test-harness-process.ps1',
 'dev-scripts/tests/fixtures/offline_game.py',
 'dev-docs/clickmaps/schema.json', 'dev-docs/clickmaps/protocol.md',
 'dev-docs/clickmaps/test-app-calayer.json',
 'dev-docs/clickmaps/references/test-app-menu.png',
 'dev-docs/clickmaps/references/test-app-calayer.png',
 'dev-docs/testing/test-app-ui-map.json', 'dev-docs/testing/README.md'
)
$entries = @()
foreach ($relative in $files) {
    $from = Join-Path $sourceRoot $relative
    $to = Join-Path $snapshot $relative
    if (-not (Test-Path -LiteralPath $from -PathType Leaf)) { throw "Missing source: $relative" }
    if (-not $PreservePackaged -and (Test-Path -LiteralPath $to) -and
        (Get-FileHash -LiteralPath $from).Hash -ne (Get-FileHash -LiteralPath $to).Hash) {
        throw "Preserve the previous snapshot: $to has different content"
    }
    New-Item -ItemType Directory -Force -Path (Split-Path -Parent $to) | Out-Null
    if (-not ($PreservePackaged -and (Test-Path -LiteralPath $to))) {
        Copy-Item -LiteralPath $from -Destination $to
    }
    $entries += [ordered]@{ source = $relative; packaged = "scripts/harness/$relative"; sourceSha256 = (Get-FileHash -LiteralPath $from -Algorithm SHA256).Hash.ToLowerInvariant() }
}
Copy-Item -LiteralPath (Join-Path $sourceRoot 'LICENSE') -Destination (Join-Path $packageRoot 'LICENSE')
$revision = (& git -C $sourceRoot rev-parse HEAD).Trim()
if ($LASTEXITCODE -ne 0) { throw 'Cannot identify source revision' }
$dirty = @(& git -C $sourceRoot status --porcelain -- $files).Count -gt 0
$manifest = [ordered]@{ schemaVersion = 1; sourceRepository = 'https://github.com/joewebkid/SuperDuper'; sourceRevision = $revision; includesUncommittedSourceChanges = $dirty; files = $entries }
New-Item -ItemType Directory -Force -Path (Join-Path $skillRoot 'references') | Out-Null
$manifest | ConvertTo-Json -Depth 6 | Set-Content -Encoding UTF8 -LiteralPath (Join-Path $skillRoot 'references/source-manifest.json')
Write-Output "Exported $($entries.Count) allowlisted files; no games, credentials, SDK or personal evidence."
