param([string]$Version = 'v0.2.0', [string]$Destination, [string]$SourceDirectory)
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
if ($Version -notmatch '^v\d+\.\d+\.\d+$') { throw 'Use an explicit release version.' }
if (-not $SourceDirectory -and $PSScriptRoot) {
    $local = Join-Path $PSScriptRoot 'skills/charlotka-game-testing'
    if (Test-Path -LiteralPath (Join-Path $local 'SKILL.md')) { $SourceDirectory = $local }
}
if (-not $SourceDirectory) {
    $stage = Join-Path ([IO.Path]::GetTempPath()) ('charlotka-install-' + [Guid]::NewGuid().ToString('N'))
    New-Item -ItemType Directory -Path $stage | Out-Null
    $release = Invoke-RestMethod -Uri "https://api.github.com/repos/joewebkid/charlotka-game-testing/releases/tags/$Version"
    $name = 'charlotka-game-testing-' + $Version.Substring(1) + '.zip'
    $asset = @($release.assets | Where-Object name -EQ $name)
    if ($asset.Count -ne 1 -or $asset[0].digest -notmatch '^sha256:([a-f0-9]{64})$') { throw 'No uniquely verified release asset.' }
    $expected = $Matches[1]
    $archive = Join-Path $stage 'skill.zip'
    Invoke-WebRequest -UseBasicParsing -Uri $asset[0].browser_download_url -OutFile $archive
    if ((Get-FileHash -LiteralPath $archive -Algorithm SHA256).Hash.ToLowerInvariant() -ne $expected) { throw 'Skill archive checksum mismatch.' }
    Expand-Archive -LiteralPath $archive -DestinationPath (Join-Path $stage 'extracted')
    $SourceDirectory = Join-Path $stage 'extracted/charlotka-game-testing'
}
$SourceDirectory = (Resolve-Path -LiteralPath $SourceDirectory).Path
& (Join-Path $SourceDirectory 'setup.ps1')
$cacheRoot = if ($env:EMUTEST_HOME) { [IO.Path]::GetFullPath($env:EMUTEST_HOME) } else {
    Join-Path ([Environment]::GetFolderPath('LocalApplicationData')) 'charlotka-test-kit'
}
$python = Join-Path $cacheRoot 'environments/v2-py312/Scripts/python.exe'
$arguments = @((Join-Path $SourceDirectory 'scripts/install.py'))
if ($Destination) { $arguments += @('--dest', $Destination) }
& $python @arguments
if ($LASTEXITCODE -ne 0) { throw 'Skill installation did not complete.' }
Write-Output 'Installed and self-tested. The skill is available on the next Codex turn.'
