param(
    [Parameter(Mandatory)] [string]$RuntimeDirectory,
    [Parameter(Mandatory)] [string]$OutputDirectory,
    [string]$NoticesDirectory,
    [switch]$OfflineWebView,
    [switch]$BaseRuntimeOnly
)

$ErrorActionPreference = 'Stop'
$repo = (Resolve-Path -LiteralPath (Join-Path $PSScriptRoot '..')).Path
$sourceRuntime = (Resolve-Path -LiteralPath $RuntimeDirectory).Path
$output = [IO.Path]::GetFullPath($OutputDirectory)
if (Test-Path -LiteralPath $output) { throw 'Choose a new packaging output directory.' }
foreach ($item in @('python.exe', 'DLLs', 'Lib/site-packages', 'native')) {
    if (-not (Test-Path -LiteralPath (Join-Path $sourceRuntime $item))) { throw "The private runtime is missing $item." }
}

$portable = Join-Path $output 'portable'
$runtime = Join-Path $portable 'lib/veil/engine'
$notices = Join-Path $portable 'notices'
New-Item -ItemType Directory -Path $runtime, $notices | Out-Null

function Copy-RuntimeDirectory([string]$Source, [string]$Destination) {
    $previous = $ErrorActionPreference
    try {
        $ErrorActionPreference = 'Continue'
        robocopy $Source $Destination /E /XJ /XD __pycache__ veil_engine /XF '*.pdb' '*.pyc' /R:1 /W:1 /NFL /NDL /NP /NJH /NJS
        if ($LASTEXITCODE -ge 8) { throw "Could not copy the runtime directory $Source." }
    } finally {
        $ErrorActionPreference = $previous
    }
}

foreach ($item in @('DLLs', 'Lib', 'native', 'share')) {
    $from = Join-Path $sourceRuntime $item
    if (Test-Path -LiteralPath $from -PathType Container) {
        Copy-RuntimeDirectory $from (Join-Path $runtime $item)
    }
}
Get-ChildItem -LiteralPath $sourceRuntime -File | Where-Object {
    $_.Extension -in @('.dll', '.txt', '._pth') -or $_.Name -eq 'python.exe'
} | Copy-Item -Destination $runtime

$modules = Join-Path $runtime 'Lib/site-packages/veil_engine'
$enginePrefix = 'engines/python/veil_engine/'
$tracked = git -C $repo ls-files -- $enginePrefix
if ($LASTEXITCODE -ne 0 -or -not $tracked) { throw 'Could not enumerate the tracked Veil engine.' }
foreach ($file in $tracked) {
    $destination = Join-Path $modules $file.Substring($enginePrefix.Length)
    New-Item -ItemType Directory -Force -Path (Split-Path -Parent $destination) | Out-Null
    Copy-Item -LiteralPath (Join-Path $repo $file) -Destination $destination
}
if ($NoticesDirectory) {
    Copy-RuntimeDirectory (Resolve-Path -LiteralPath $NoticesDirectory).Path $notices
}
Copy-Item -LiteralPath (Join-Path $repo 'docs/phase6-1-third-party-notices.md') -Destination $notices -Force
$fontLicenses = Join-Path $repo 'apps/desktop/src/assets/fonts'
Get-ChildItem -LiteralPath $fontLicenses -Filter '*-OFL.txt' | Copy-Item -Destination $notices -Force

$runtimePython = Join-Path $runtime 'python.exe'
$runtimeLock = Join-Path $repo 'engines/python/requirements-windows-x86_64.lock'
& $runtimePython -I -B (Join-Path $repo 'scripts/setup/check-runtime-pins.py') $runtimeLock
if ($LASTEXITCODE -ne 0) { throw 'The staged base Python runtime failed the Windows pin check.' }
if (!$BaseRuntimeOnly) {
    & $runtimePython -B (Join-Path $repo 'scripts/setup/tracer-runtime.py')
    if ($LASTEXITCODE -ne 0) { throw 'The staged Tracer runtime could not be prepared. Use -BaseRuntimeOnly for a Default v1 installer.' }
}
& $runtimePython -I -B -c 'import onnx, onnxruntime, tokenizers, pypdf, docx, spacy, presidio_analyzer; import veil_engine.service'
if ($LASTEXITCODE -ne 0) { throw 'The staged Windows runtime could not import its required packages.' }

$resources = @{}
$resources[$runtime.Replace('\', '/') + '/'] = 'lib/veil/engine/'
$resources[$notices.Replace('\', '/') + '/'] = 'notices/'
$webViewMode = if ($OfflineWebView) { 'offlineInstaller' } else { 'downloadBootstrapper' }
$overlay = @{
    identifier = 'org.veilapp.desktop'
    bundle = @{
        targets = @('nsis')
        resources = $resources
        windows = @{
            nsis = @{ installMode = 'currentUser'; compression = 'zlib' }
            webviewInstallMode = @{ type = $webViewMode; silent = $true }
        }
    }
}
$configuration = Join-Path $output 'tauri-windows.json'
[IO.File]::WriteAllText($configuration, ($overlay | ConvertTo-Json -Depth 8), [Text.UTF8Encoding]::new($false))

$desktop = Join-Path $repo 'apps/desktop'
$target = 'x86_64-pc-windows-msvc'
$targetRoot = if ($env:CARGO_TARGET_DIR) { $env:CARGO_TARGET_DIR } else { Join-Path $desktop 'src-tauri/target' }
$previousRevision = $env:VEIL_BUILD_REVISION
$revision = git -C $repo rev-parse HEAD
if ($LASTEXITCODE -ne 0) { throw 'Could not read the source revision.' }
Push-Location $desktop
try {
    $env:VEIL_BUILD_REVISION = $revision
    if (-not [IO.Path]::IsPathRooted($targetRoot)) {
        $targetRoot = Join-Path (Join-Path $desktop 'src-tauri') $targetRoot
    }
    $targetRoot = [IO.Path]::GetFullPath($targetRoot)
    $release = Join-Path $targetRoot "$target/release"
    $buildStart = [DateTime]::UtcNow
    $ErrorActionPreference = 'Continue'
    & './node_modules/.bin/tauri.cmd' build --target $target --bundles nsis --config $configuration --no-sign --ci -- --locked
    $buildExit = $LASTEXITCODE
} finally {
    $env:VEIL_BUILD_REVISION = $previousRevision
    $ErrorActionPreference = 'Stop'
    Pop-Location
}

$binaries = @((Join-Path $release 'Veil.exe'), (Join-Path $release 'app.exe'))
$built = $binaries | Where-Object { Test-Path -LiteralPath $_ -PathType Leaf } |
    Get-Item | Where-Object { $_.LastWriteTimeUtc -ge $buildStart.AddSeconds(-2) } | Select-Object -First 1
if ($built) {
    Copy-Item -LiteralPath $built.FullName -Destination (Join-Path $portable 'Veil.exe')
}
if ($buildExit -ne 0) { throw "Tauri bundling failed (exit $buildExit). Inspect $output for any freshly built portable executable." }
if (-not $built) { throw 'Could not identify the newly built desktop executable.' }
$installer = Get-ChildItem -LiteralPath (Join-Path $release 'bundle/nsis') -Filter '*-setup.exe' |
    Where-Object { $_.LastWriteTimeUtc -ge $buildStart.AddSeconds(-2) } | Select-Object -First 1
if (-not $installer) { throw 'The NSIS installer was not produced.' }
$setup = Join-Path $output 'Veil-Office-Setup.exe'
Copy-Item -LiteralPath $installer.FullName -Destination $setup

$portableBytes = (Get-ChildItem -LiteralPath $portable -Recurse -File | Measure-Object Length -Sum).Sum
$setupFile = Get-Item -LiteralPath $setup
$report = [ordered]@{
    tracerRuntimeIncluded = !$BaseRuntimeOnly
    installer = $setup
    installerBytes = $setupFile.Length
    installerSha256 = (Get-FileHash -LiteralPath $setup -Algorithm SHA256).Hash.ToLowerInvariant()
    portable = $portable
    portableBytes = $portableBytes
    webViewMode = $webViewMode
}
$report | ConvertTo-Json | Set-Content -LiteralPath (Join-Path $output 'package-report.json') -Encoding utf8
$report
