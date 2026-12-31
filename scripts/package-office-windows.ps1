param(
    [Parameter(Mandatory)] [string]$RuntimeDirectory,
    [Parameter(Mandatory)] [string]$OutputDirectory,
    [Parameter(Mandatory)] [string]$PdfWheelDirectory,
    [string]$NsisTemplate,
    [string]$BuildPython = 'python',
    [string]$NoticesDirectory,
    [switch]$OfflineWebView,
    [switch]$ReviewBuild,
    [switch]$StageOnly
)

$ErrorActionPreference = 'Stop'
if (!$StageOnly -and !$NsisTemplate) { throw 'Supply the pinned upstream NSIS template with -NsisTemplate.' }
$repo = (Resolve-Path -LiteralPath (Join-Path $PSScriptRoot '..')).Path
if (!$StageOnly) {
    & node (Join-Path $PSScriptRoot 'windows/check-frontend-lock.mjs')
    if ($LASTEXITCODE -ne 0) { throw 'The installed frontend dependencies do not match the locked versions.' }
}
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
    $_.Extension -in @('.dll', '.txt', '._pth') -or $_.Name -in @('python.exe', 'LICENSE', 'LICENSE.rst')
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
Copy-Item -LiteralPath (Join-Path $repo 'LICENSE'), (Join-Path $repo 'docs/WINDOWS_DISTRIBUTION.md'), (Join-Path $repo 'apps/desktop/public/Tabler-Icons-LICENSE.txt') -Destination $notices -Force
$fontLicenses = Join-Path $repo 'apps/desktop/src/assets/fonts'
Get-ChildItem -LiteralPath $fontLicenses -Filter '*-OFL.txt' | Copy-Item -Destination $notices -Force

$runtimePython = Join-Path $runtime 'python.exe'
$runtimeLock = Join-Path $repo 'engines/python/requirements-windows-x86_64.lock'
& $runtimePython -I -B (Join-Path $repo 'scripts/setup/check-runtime-pins.py') $runtimeLock
if ($LASTEXITCODE -ne 0) { throw 'The staged base Python runtime failed the Windows pin check.' }
$pdfLock = Join-Path $repo 'engines/python/requirements-pdf-release-windows-x86_64.lock'
$wheelDirectory = (Resolve-Path -LiteralPath $PdfWheelDirectory).Path
& $BuildPython -I -m pip --disable-pip-version-check install --no-index --no-deps --only-binary ':all:' --require-hashes --no-compile --find-links $wheelDirectory --target (Join-Path $runtime 'Lib/site-packages') -r $pdfLock
if ($LASTEXITCODE -ne 0) { throw 'The pinned PDF runtime could not be staged from the verified wheel directory.' }
& $runtimePython -I -B (Join-Path $repo 'scripts/setup/check-runtime-pins.py') $runtimeLock $pdfLock
if ($LASTEXITCODE -ne 0) { throw 'The staged PDF runtime failed the Windows pin check.' }
& $runtimePython -I -B -c 'from importlib.util import find_spec; assert find_spec(''torch'') is None, ''Choose a base runtime without optional Torch''; import onnx, onnxruntime, tokenizers, pypdf, pymupdf, docx, spacy, presidio_analyzer; import veil_engine.service'
if ($LASTEXITCODE -ne 0) { throw 'The staged Windows runtime could not import its required packages.' }
& $runtimePython -I -B (Join-Path $repo 'scripts/test-windows-release-pdf.py')
if ($LASTEXITCODE -ne 0) { throw 'The staged Windows runtime failed the PDF export checks.' }

$revision = git -C $repo rev-parse HEAD
if ($LASTEXITCODE -ne 0) { throw 'Could not read the source revision.' }
$sourceUrl = "https://github.com/BassBess/veil/tree/$revision"
$sourceChanges = Join-Path $notices 'VEIL-REVIEW.patch'
git -c core.safecrlf=false -C $repo diff --binary --no-ext-diff "--output=$sourceChanges" HEAD --
if ($LASTEXITCODE -ne 0) { throw 'Could not capture the source changes used for this package.' }
$sourceModified = (Get-Item -LiteralPath $sourceChanges).Length -gt 0
if (!$sourceModified) { Remove-Item -LiteralPath $sourceChanges }
$sourceState = if ($sourceModified) {
    'Apply the included VEIL-REVIEW.patch to the base revision to recover the exact private review source.'
} else { 'This build uses the recorded source revision.' }
@("Veil base source revision: $revision", "Source and build instructions: $sourceUrl", $sourceState,
  "Build guide: $sourceUrl/docs/OFFICE_PACKAGING.md",
  'PyMuPDF Lite 2.3 upstream source and license: https://pypi.org/project/pymupdf-lite/2.3/#files') |
    Set-Content -LiteralPath (Join-Path $notices 'VEIL-SOURCE.txt') -Encoding utf8
if ($StageOnly) {
    Write-Output "Verified staged runtime: $runtime"
    return
}
Push-Location $repo
try {
    & $runtimePython -I -B (Join-Path $repo 'scripts/package-windows-full.py') --notices-only $notices
    if ($LASTEXITCODE -ne 0) { throw 'The installer dependency notices could not be generated from cached sources.' }
} finally {
    Pop-Location
}

$resources = @{}
$resources[$runtime.Replace('\', '/') + '/'] = 'lib/veil/engine/'
$resources[$notices.Replace('\', '/') + '/'] = 'notices/'
$webViewMode = if ($OfflineWebView) { 'offlineInstaller' } else { 'downloadBootstrapper' }
$applicationIdentifier = if ($ReviewBuild) { 'org.veilapp.windowsrelease.review' } else { 'org.veilapp.desktop' }
$desktop = Join-Path $repo 'apps/desktop'
$baseConfiguration = Get-Content -LiteralPath (Join-Path $desktop 'src-tauri/tauri.conf.json') -Raw | ConvertFrom-Json
. (Join-Path $PSScriptRoot 'windows/setup-wizard.ps1')
$advancedBytes = & $runtimePython -I -B -c 'from veil_engine.language_pack import SIZES; from veil_engine.tracer_provision import runtime_lock; print(sum(SIZES.values()) + sum(item[''size''] for item in runtime_lock()[0][''wheels''].values()))'
if ($LASTEXITCODE -ne 0 -or $advancedBytes -notmatch '^\d+$') { throw 'Could not read the pinned Advanced download size.' }
$wizard = New-VeilSetupWizard $repo $output $NsisTemplate ([long]$advancedBytes)
$overlay = @{
    identifier = $applicationIdentifier
    bundle = @{
        publisher = 'Veil Contributors'
        copyright = "Copyright $([char]0x00A9) Veil contributors"
        targets = @('nsis')
        resources = $resources
        windows = @{
            nsis = $wizard
            webviewInstallMode = @{ type = $webViewMode; silent = $true }
        }
    }
}
if ($ReviewBuild) { $overlay.productName = 'Veil Setup Review' }
$configuration = Join-Path $output 'tauri-windows.json'
[IO.File]::WriteAllText($configuration, ($overlay | ConvertTo-Json -Depth 8), [Text.UTF8Encoding]::new($false))

$target = 'x86_64-pc-windows-msvc'
$targetRoot = if ($env:CARGO_TARGET_DIR) { $env:CARGO_TARGET_DIR } else { Join-Path $desktop 'src-tauri/target' }
$previousRevision = $env:VEIL_BUILD_REVISION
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

if ($buildExit -ne 0) { throw "Tauri bundling failed (exit $buildExit)." }
# The pinned Tauri config has a single Cargo binary named app, with no
# mainBinaryName override. An old Veil.exe in the target directory is irrelevant.
$built = Get-Item -LiteralPath (Join-Path $release 'app.exe')
if ($built.PSIsContainer -or $built.LastWriteTimeUtc -lt $buildStart.AddSeconds(-2)) {
    throw 'The expected Cargo app.exe is stale or missing.'
}
$portableExe = Join-Path $portable 'Veil.exe'
Copy-Item -LiteralPath $built.FullName -Destination $portableExe
$installedHash = & $runtimePython -I -B (Join-Path $PSScriptRoot 'windows/nsis-payload.py') $built.FullName
if ($LASTEXITCODE -ne 0 -or $installedHash -cnotmatch '^[a-f0-9]{64}$') {
    throw 'Could not derive the expected unsigned NSIS payload checksum.'
}
$installer = @(Get-ChildItem -LiteralPath (Join-Path $release 'bundle/nsis') -File -Filter '*-setup.exe' |
    Where-Object { $_.LastWriteTimeUtc -ge $buildStart.AddSeconds(-2) })
if ($installer.Count -ne 1) { throw 'The build produced a missing or ambiguous fresh NSIS installer.' }
$setup = Join-Path $output 'Veil-Setup.exe'
Copy-Item -LiteralPath $installer[0].FullName -Destination $setup

$portableBytes = (Get-ChildItem -LiteralPath $portable -Recurse -File | Measure-Object Length -Sum).Sum
$setupFile = Get-Item -LiteralPath $setup
$report = [ordered]@{
    sourceRevision = $revision
    sourceModified = $sourceModified
    applicationVersion = $baseConfiguration.version
    applicationIdentifier = $applicationIdentifier
    reviewBuild = [bool]$ReviewBuild
    originalLayoutPdfIncluded = $true
    modelWeightsIncluded = $false
    tracerRuntimeIncluded = $false
    installer = $setup
    installerBytes = $setupFile.Length
    installerSha256 = (Get-FileHash -LiteralPath $setup -Algorithm SHA256).Hash.ToLowerInvariant()
    portable = $portable
    portableBytes = $portableBytes
    portableExeSha256 = (Get-FileHash -LiteralPath $portableExe -Algorithm SHA256).Hash.ToLowerInvariant()
    installedExeName = $built.Name
    installedExeBytes = $built.Length
    installedExeSha256 = $installedHash
    webViewMode = $webViewMode
}
$report | ConvertTo-Json | Set-Content -LiteralPath (Join-Path $output 'package-report.json') -Encoding utf8
$report
