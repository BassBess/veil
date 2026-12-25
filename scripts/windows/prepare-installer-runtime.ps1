param(
    [Parameter(Mandatory)]
    [string]$WorkDirectory
)

$ErrorActionPreference = 'Stop'
$PSNativeCommandUseErrorActionPreference = $true

$repo = (Resolve-Path "$PSScriptRoot/../..").Path
Set-Location $repo

$work = [IO.Path]::GetFullPath($WorkDirectory)
$prefix = Join-Path $work 'runtime'
$engine = Join-Path $prefix 'py'
$notices = Join-Path $prefix 'notices'
$wheels = Join-Path $work 'wheels'
$out = Join-Path $work 'sources'

if (Test-Path $work) {
    throw "Choose a new runtime preparation directory."
}

New-Item -ItemType Directory -Force -Path `
    $work, $prefix, $notices, $wheels, $out | Out-Null

# Reuse the pinned CPython archive from the existing preview builder.
$asset = 'cpython-3.12.16%2B20261208-x86_64-pc-windows-msvc-install_only.tar.gz'
$digest = 'a5cba4b190026e24b39c7c86393158f3efb13650ae082620470fdc8cdab7bd74'
$archive = Join-Path $work 'python.tar.gz'

curl.exe -fL --retry 3 `
    "https://github.com/astral-sh/python-build-standalone/releases/download/20261208/$asset" `
    -o $archive

if ((Get-FileHash $archive -Algorithm SHA256).Hash -ne $digest) {
    throw 'Python archive checksum mismatch.'
}

tar.exe -xf $archive -C $work
Move-Item "$work/python" $engine

$python = Join-Path $engine 'python.exe'
$lock = 'engines/python/requirements-windows-x86_64.lock'
$pdfLock = 'engines/python/requirements-pdf-release-windows-x86_64.lock'

& $python -I -B -m pip --isolated --disable-pip-version-check download `
    --require-hashes --only-binary=:all: `
    --index-url https://pypi.org/simple `
    --dest $wheels -r $lock

& $python -I -B -m pip --isolated --disable-pip-version-check install `
    --require-hashes --only-binary=:all: --no-compile `
    --no-index --find-links $wheels -r $lock

& $python -I -B -m pip --isolated --disable-pip-version-check check

# Stage and verify the existing engine.
Copy-Item -Recurse engines/python/veil_engine `
    "$engine/Lib/site-packages/veil_engine"

& $python -I -B scripts/restore-windows-classifiers.py
& $python -I -B scripts/setup/check-runtime-pins.py $lock

# Reuse the existing hash-verified native PDF dependency builder.
& $python -I -B -c 'import runpy,sys; from pathlib import Path; m=runpy.run_path("scripts/package-windows-full.py"); m["add_pdf"](*map(Path,sys.argv[1:]))' `
    $prefix $work $out

# Download the actual release PDF wheel without installing it yet.
# Assil's installer builder performs the final installation and checks.
& $python -I -B -m pip --isolated --disable-pip-version-check download `
    --require-hashes --no-deps --only-binary=:all: `
    --index-url https://pypi.org/simple `
    --dest $wheels -r $pdfLock

# Preserve Python runtime provenance.
"$asset $digest" |
    Set-Content "$notices/windows-python.txt" -Encoding ascii

Copy-Item $lock, $pdfLock -Destination $notices

# Remove development-only files, as in the preview builder.
foreach ($relative in @(
    'Lib/site-packages/onnx/backend/test/data',
    'Lib/test'
)) {
    $target = Join-Path $engine $relative
    if (Test-Path $target) {
        Remove-Item $target -Recurse -Force
    }
}

Get-ChildItem $engine -Recurse -Directory -Filter __pycache__ |
    Remove-Item -Recurse -Force

Get-ChildItem $engine -Recurse -File -Filter '*.pdb' |
    Remove-Item -Force

Write-Host "Private Python runtime: $engine"
Write-Host "Verified wheel directory: $wheels"
Write-Host "Dependency notices: $notices"
Write-Host "Native sources: $out"
