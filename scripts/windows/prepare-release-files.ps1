param(
    [Parameter(Mandatory)] [string]$PackageReport,
    [Parameter(Mandatory)] [string]$OutputDirectory
)

$ErrorActionPreference = 'Stop'
$repo = (Resolve-Path -LiteralPath (Join-Path $PSScriptRoot '../..')).Path
$report = Get-Content -LiteralPath $PackageReport -Raw | ConvertFrom-Json
if ($report.reviewBuild -or $report.applicationIdentifier -ne 'org.veilapp.desktop' -or
    $report.applicationVersion -notmatch '^\d+\.\d+\.\d+$' -or $report.sourceRevision -notmatch '^[a-f0-9]{40}$') {
    throw 'Supply the report from a production-identity Windows package.'
}
$revision = git -C $repo rev-parse --verify "$($report.sourceRevision)^{commit}"
if ($LASTEXITCODE -or $revision -ne $report.sourceRevision) { throw 'The installer source commit is unavailable.' }

$installer = Get-Item -LiteralPath $report.installer
$digest = (Get-FileHash -LiteralPath $installer.FullName -Algorithm SHA256).Hash.ToLowerInvariant()
if ($digest -ne $report.installerSha256 -or $installer.Length -ne $report.installerBytes) {
    throw 'The installer differs from its package report.'
}

$portable = (Resolve-Path -LiteralPath $report.portable).Path
$notices = (Resolve-Path -LiteralPath (Join-Path $portable 'notices')).Path
$sourceNotice = Get-Content -LiteralPath (Join-Path $notices 'VEIL-SOURCE.txt') -Raw
if (!$sourceNotice.Contains($revision)) { throw 'The package notices identify a different source revision.' }
$output = [IO.Path]::GetFullPath($OutputDirectory)
if (Test-Path -LiteralPath $output) { throw 'Choose a new release output directory.' }
New-Item -Path $output -ItemType Directory | Out-Null

$version = $report.applicationVersion
$setup = Join-Path $output "Veil-$version-windows-x64-setup.exe"
$source = Join-Path $output $(if ($report.sourceModified) { "Veil-$version-source-base.zip" } else { "Veil-$version-source.zip" })
$noticeArchive = Join-Path $output "Veil-$version-windows-x64-notices.zip"
$runtimeManifest = Join-Path $output 'native-runtime-sha256.txt'
$native = (Resolve-Path -LiteralPath (Join-Path $portable 'lib/veil/engine/native')).Path
$checksums = Join-Path $output 'SHA256SUMS.txt'

Copy-Item -LiteralPath $installer.FullName -Destination $setup
$archiveArgs = @('-C', $repo, 'archive', '--format=zip', "--prefix=veil-$version/", "--output=$source", $revision)
& git @archiveArgs
if ($LASTEXITCODE) { throw 'Could not archive the installer base source revision.' }
if ($report.sourceModified -and !(Test-Path -LiteralPath (Join-Path $notices 'VEIL-REVIEW.patch') -PathType Leaf)) {
    throw 'The private review source patch is missing.'
}
Add-Type -AssemblyName System.IO.Compression.FileSystem
$runtime = Join-Path $portable 'lib/veil/engine'
$wheelDirectory = Join-Path $runtime 'Lib/site-packages'
$archive = [IO.Compression.ZipFile]::Open($noticeArchive, 'Create')
try {
    foreach ($file in Get-ChildItem -LiteralPath $notices -File -Recurse) {
        $relative = $file.FullName.Substring($notices.Length + 1).Replace('\', '/')
        [void][IO.Compression.ZipFileExtensions]::CreateEntryFromFile($archive, $file.FullName, "notices/$relative")
    }
    $pythonLicense = @('LICENSE.txt', 'LICENSE', 'LICENSE.rst', 'Lib/LICENSE.txt') |
        ForEach-Object { Join-Path $runtime $_ } | Where-Object { Test-Path -LiteralPath $_ -PathType Leaf } |
        Select-Object -First 1
    if (!$pythonLicense) { throw 'The packaged CPython license is missing.' }
    [void][IO.Compression.ZipFileExtensions]::CreateEntryFromFile($archive, $pythonLicense, 'python/CPython-LICENSE.txt')
    foreach ($wheel in Get-ChildItem -LiteralPath $wheelDirectory -Directory -Filter '*.dist-info') {
        foreach ($file in Get-ChildItem -LiteralPath $wheel.FullName -File -Recurse) {
            $relative = $file.FullName.Substring($wheel.FullName.Length + 1).Replace('\', '/')
            if ($relative.StartsWith('licenses/') -or $file.Name -match '^(LICENSE|LICENCE|NOTICE|COPYING|COPYRIGHT)') {
                [void][IO.Compression.ZipFileExtensions]::CreateEntryFromFile($archive, $file.FullName, "python/$($wheel.Name)/$relative")
            }
        }
    }
} finally {
    $archive.Dispose()
}

function Format-Checksum([string]$File, [string]$Name) {
    $sha = (Get-FileHash -LiteralPath $File -Algorithm SHA256).Hash.ToLowerInvariant()
    "$sha  $Name"
}

Get-ChildItem -LiteralPath $runtime -File -Recurse | Where-Object {
    $_.FullName.StartsWith($native + '\', [StringComparison]::OrdinalIgnoreCase) -or $_.Extension -in '.dll', '.pyd', '.exe'
} | Sort-Object FullName | ForEach-Object {
    $relative = $_.FullName.Substring($runtime.Length + 1).Replace('\', '/')
    Format-Checksum $_.FullName $relative
} | Set-Content -LiteralPath $runtimeManifest -Encoding ascii

$releaseChecksums = foreach ($file in @($setup, $source, $noticeArchive, $runtimeManifest)) {
    Format-Checksum $file ([IO.Path]::GetFileName($file))
}
$releaseChecksums | Set-Content -LiteralPath $checksums -Encoding ascii

"Release candidate files prepared at $output"
