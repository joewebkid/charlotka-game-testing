param([Parameter(ValueFromRemainingArguments=$true)][string[]]$Arguments)
$ErrorActionPreference = 'Stop'
& (Join-Path $PSScriptRoot 'setup.ps1')
$cacheRoot = if ($env:EMUTEST_HOME) { [IO.Path]::GetFullPath($env:EMUTEST_HOME) } else {
    Join-Path ([Environment]::GetFolderPath('LocalApplicationData')) 'charlotka-test-kit'
}
$python = Join-Path $cacheRoot 'environments/v2-py312/Scripts/python.exe'
& $python (Join-Path $PSScriptRoot 'scripts/emutest.py') @Arguments
exit $LASTEXITCODE
