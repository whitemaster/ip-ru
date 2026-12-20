param([switch]$Standalone)
$ErrorActionPreference = 'Stop'
$env:PYTHONUTF8 = '1'
Set-Location -LiteralPath $PSScriptRoot
$runtime = '.runtime-3.12.16'
foreach ($exe in @('.\.venv\Scripts\python.exe', ".\$runtime\python.exe")) {
    if (Test-Path -LiteralPath $exe -PathType Leaf) {
        & $exe prepare.py
        exit $LASTEXITCODE
    }
}
if (!$Standalone) {
    foreach ($name in 'py.exe','python.exe','python3.exe') {
        $cmd = Get-Command $name -CommandType Application -ErrorAction SilentlyContinue | Select-Object -First 1
        if (!$cmd -or $cmd.Source -like '*\Microsoft\WindowsApps\*') { continue }
        $options = @()
        if ($name -eq 'py.exe') { $options = @('-3.12') }
        & $cmd.Source @options -I -c 'import sys, venv, ensurepip; sys.exit(sys.version_info[:2] != (3, 12))'
        if ($LASTEXITCODE -eq 0) {
            & $cmd.Source @options prepare.py
            exit $LASTEXITCODE
        }
    }
}
if (Test-Path -LiteralPath $runtime) { throw 'Existing runtime directory needs inspection' }
$arch = $env:PROCESSOR_ARCHITECTURE
if ($env:PROCESSOR_ARCHITEW6432) { $arch = $env:PROCESSOR_ARCHITEW6432 }
switch ($arch) {
    AMD64 {
        $platform = 'x86_64'
        $digest = '51ce1061f62891598a63d3adefd55d4e6381ac82f2d2dbc7fe352511789831da'
    }
    ARM64 {
        $platform = 'aarch64'
        $digest = '64477f2573a4acc1c61310ea50e5d02320da04c0529a61e1f93bc52325b53fcc'
    }
    default { throw 'Unsupported Windows architecture' }
}
$url = "https://github.com/astral-sh/python-build-standalone/releases/download/20261215/cpython-3.12.16%2B20261215-$platform-pc-windows-msvc-install_only_stripped.tar.gz"
$tmp = New-Item -ItemType Directory -Path ('.bootstrap-' + [guid]::NewGuid().ToString('N'))
try {
    $file = Join-Path $tmp.FullName 'python.tar.gz'
    & "$env:SystemRoot\System32\curl.exe" -q -fsSL --proto '=https' --retry 2 --max-time 300 -o $file $url
    if ($LASTEXITCODE -ne 0) { throw 'Could not download Python' }
    if ((Get-FileHash -LiteralPath $file -Algorithm SHA256).Hash -ne $digest) { throw 'Python checksum mismatch' }
    & "$env:SystemRoot\System32\tar.exe" -xzf $file -C $tmp.FullName
    if ($LASTEXITCODE -ne 0) { throw 'Could not extract Python' }
    & "$($tmp.FullName)\python\python.exe" -I -c 'import ensurepip, venv'
    if ($LASTEXITCODE -ne 0) { throw 'Python installation failed' }
    Move-Item -LiteralPath (Join-Path $tmp.FullName 'python') -Destination $runtime
} finally {
    Remove-Item -LiteralPath $tmp.FullName -Recurse -Force
}
& ".\$runtime\python.exe" prepare.py
exit $LASTEXITCODE
