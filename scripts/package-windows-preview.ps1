$ErrorActionPreference = "Stop"
$PSNativeCommandUseErrorActionPreference = $true

$repo = (Get-Location).Path
$work = Join-Path $repo "staging"
$prefix = Join-Path $work "Veil"
$engine = Join-Path $prefix "py"
$out = Join-Path $repo "out"
$notices = Join-Path $prefix "notices"
$wheelhouse = Join-Path $work "wheels"

New-Item -ItemType Directory $work, $prefix, $out, $notices, $wheelhouse | Out-Null

$asset = "cpython-3.12.16%2B20261208-x86_64-pc-windows-msvc-install_only.tar.gz"
$archive = Join-Path $work "python.tar.gz"
curl.exe -fL --retry 3 "https://github.com/astral-sh/python-build-standalone/releases/download/20261208/$asset" -o $archive
if ((Get-FileHash $archive -Algorithm SHA256).Hash -ne "a5cba4b190026e24b39c7c86393158f3efb13650ae082620470fdc8cdab7bd74") {
    throw "Python archive checksum mismatch."
}
tar.exe -xf $archive -C $work
Move-Item "$work\python" $engine

$python = Join-Path $engine "python.exe"
$lock = "engines/python/requirements-windows-x86_64.lock"
& $python -I -B -m pip --isolated --disable-pip-version-check download --require-hashes --only-binary=:all: --index-url https://pypi.org/simple --dest $wheelhouse -r $lock
& $python -I -B -m pip --isolated --disable-pip-version-check install --require-hashes --only-binary=:all: --no-compile --no-index --find-links $wheelhouse -r $lock
& $python -I -B -m pip --isolated --disable-pip-version-check check
& $python -B scripts/setup/tracer-runtime.py
Copy-Item -Recurse engines/python/veil_engine "$engine\Lib\site-packages\veil_engine"
& $python -I -B scripts/restore-windows-classifiers.py

# ONNX's conformance corpus, Python's regression suite and bytecode caches
# are development inputs. Preserve Python/ONNX modules and notices.
foreach ($relative in @("Lib\site-packages\onnx\backend\test\data", "Lib\test")) {
    $target = Join-Path $engine $relative
    if (Test-Path -LiteralPath $target) {
        Remove-Item -LiteralPath $target -Recurse -Force
    }
}
Get-ChildItem -LiteralPath $engine -Recurse -Directory -Filter __pycache__ |
    Remove-Item -Recurse -Force
Get-ChildItem -LiteralPath $engine -Recurse -File -Filter '*.pdb' |
    Remove-Item -Force

Copy-Item apps/desktop/src-tauri/target/release/app.exe "$prefix\Veil.exe"

# Use the toolchain's redistributable CRT, with app-local DLLs for both
# the native executable and Python. Preserve the standalone Python CRT.
$vswhere = "${env:ProgramFiles(x86)}\Microsoft Visual Studio\Installer\vswhere.exe"
$vs = & $vswhere -latest -property installationPath
$crt = Get-ChildItem "$vs\VC\Redist\MSVC\*\x64\Microsoft.VC*.CRT" -Directory |
    Sort-Object { [version]$_.Parent.Parent.Name } -Descending | Select-Object -First 1
if (!$crt) {
    throw "Visual C++ redistributable directory is missing."
}
Get-ChildItem -LiteralPath $crt.FullName -Filter "*.dll" -File | ForEach-Object {
    Copy-Item $_.FullName $prefix
    if (!(Test-Path (Join-Path $engine $_.Name))) {
        Copy-Item $_.FullName $engine
    }
}
Get-ChildItem -LiteralPath $prefix -Filter "*.dll" -File | ForEach-Object {
    "$($_.Name) $($_.VersionInfo.FileVersion) $((Get-FileHash $_.FullName).Hash)"
} | Set-Content "$notices\windows-crt.txt" -Encoding ascii
$asset + " a5cba4b190026e24b39c7c86393158f3efb13650ae082620470fdc8cdab7bd74" |
    Set-Content "$notices\windows-python.txt" -Encoding ascii

Copy-Item docs/phase6-1-third-party-notices.md, docs/windows-full-preview.md, $lock $notices
Copy-Item apps/desktop/src/assets/fonts/*-OFL.txt $notices
$revision = git rev-parse HEAD
if ($env:GITHUB_SHA -and $revision -ne $env:GITHUB_SHA) {
    throw "Checkout does not match the workflow revision."
}
$revision | Set-Content "$notices\source-revision.txt" -Encoding ascii
$config = Get-Content apps/desktop/src-tauri/tauri.conf.json -Raw | ConvertFrom-Json
$config.identifier | Set-Content "$prefix\app-id.txt" -Encoding ascii
Copy-Item -LiteralPath "scripts/windows/Launch Veil.cmd", "scripts/windows/INSTALL.txt" $prefix
Copy-Item scripts/windows-seed-models.py "$prefix\setup.py"

& $python -I -B scripts/package-windows-full.py $prefix $work $out
