param([switch]$WithAdb, [switch]$SkipSelfTest)
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
$cacheRoot = if ($env:EMUTEST_HOME) { [IO.Path]::GetFullPath($env:EMUTEST_HOME) } else {
    Join-Path ([Environment]::GetFolderPath('LocalApplicationData')) 'charlotka-test-kit'
}
if ($cacheRoot -eq [IO.Path]::GetPathRoot($cacheRoot) -or $cacheRoot -eq $env:USERPROFILE) {
    throw 'EMUTEST_HOME must name a dedicated application directory.'
}
$arch = if ($env:PROCESSOR_ARCHITEW6432) { $env:PROCESSOR_ARCHITEW6432 } else { $env:PROCESSOR_ARCHITECTURE }
$platform = switch ($arch.ToUpperInvariant()) { 'AMD64' {'windows-x86_64'} 'ARM64' {'windows-arm64'} default { throw "Unsupported architecture: $arch" } }
$row = @(Get-Content -LiteralPath (Join-Path $PSScriptRoot 'references/bootstrap-uv.tsv') |
    Where-Object { $_ -match "^$platform\s" })
if ($row.Count -ne 1) { throw 'No unique pinned bootstrap for this platform.' }
$parts = $row[0] -split '\s+'
$uvRoot = Join-Path $cacheRoot 'bootstrap/uv-0.14.0'
$uv = Join-Path $uvRoot 'uv.exe'
if (-not (Test-Path -LiteralPath $uv)) {
    $staging = Join-Path $cacheRoot ('staging/uv-' + [Guid]::NewGuid().ToString('N'))
    New-Item -ItemType Directory -Force -Path $staging | Out-Null
    $archive = Join-Path $staging 'uv.zip'
    Invoke-WebRequest -UseBasicParsing -Uri $parts[1] -OutFile $archive
    if ((Get-FileHash -LiteralPath $archive -Algorithm SHA256).Hash.ToLowerInvariant() -ne $parts[2]) { throw 'Bootstrap archive checksum mismatch.' }
    Expand-Archive -LiteralPath $archive -DestinationPath (Join-Path $staging 'unpacked')
    $candidate = @(Get-ChildItem -LiteralPath (Join-Path $staging 'unpacked') -Recurse -Filter uv.exe -File)
    if ($candidate.Count -ne 1) { throw 'Unexpected bootstrap archive.' }
    New-Item -ItemType Directory -Force -Path $uvRoot | Out-Null
    Copy-Item -LiteralPath $candidate[0].FullName -Destination $uv
}
$env:UV_CACHE_DIR = Join-Path $cacheRoot 'cache'
$env:UV_PYTHON_INSTALL_DIR = Join-Path $cacheRoot 'python'
$env:UV_PYTHON_INSTALL_BIN = '0'
$venv = Join-Path $cacheRoot 'environments/v2-py312'
$python = Join-Path $venv 'Scripts/python.exe'
if (-not (Test-Path -LiteralPath $python)) {
    & $uv venv --python 3.12 --managed-python $venv
    if ($LASTEXITCODE -ne 0) { throw 'Managed Python installation failed.' }
}
$arguments = @((Join-Path $PSScriptRoot 'scripts/bootstrap.py'), '--uv', $uv, '--home', $cacheRoot)
if ($WithAdb) { $arguments += '--with-adb' }
if ($SkipSelfTest) { $arguments += '--skip-selftest' }
& $python @arguments
if ($LASTEXITCODE -ne 0) { throw 'Setup did not complete; inspect the setup report.' }
