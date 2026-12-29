# Run only in the disposable Windows packaging job. This installs the actual candidate.
$ErrorActionPreference = 'Stop'
$PSNativeCommandUseErrorActionPreference = $true
if ($env:VEIL_RUNNER -ne 'github-hosted' -or $env:RUNNER_OS -ne 'Windows') {
    throw 'This smoke test requires a disposable Windows hosted runner.'
}
$output = "$env:RUNNER_TEMP/veil-installer"
$install = Join-Path $env:RUNNER_TEMP 'VeilInstalled'
if (Test-Path -LiteralPath $install) { throw 'Expected an empty installation target.' }
# NSIS requires /D last.
$setup = Start-Process -FilePath "$output/Veil-Setup.exe" `
    -ArgumentList "/S /D=$install" -Wait -PassThru
if ($setup.ExitCode -ne 0) { throw "Setup failed ($($setup.ExitCode))." }
$apps = @(Get-ChildItem -LiteralPath $install -File | Where-Object { $_.Name -in 'app.exe', 'Veil.exe' })
if ($apps.Count -ne 1) { throw 'Missing or ambiguous installed Veil executable.' }
$exe = $apps[0].FullName
if ((Get-FileHash $exe).Hash -ne (Get-FileHash "$output/portable/Veil.exe").Hash) {
    throw 'Installed Veil does not match the staged executable.'
}
foreach ($path in 'lib/veil/engine/python.exe', 'lib/veil/engine/native/fonts.conf', 'notices/VEIL-SOURCE.txt') {
    if ((Get-FileHash "$install/$path").Hash -ne (Get-FileHash "$output/portable/$path").Hash) {
        throw "Installed resource mismatch at $path"
    }
}
$result = Start-Process -FilePath $exe -WorkingDirectory $install `
    -ArgumentList '--check-runtime' -Wait -PassThru `
    -RedirectStandardOutput "$output/installed-check.txt" `
    -RedirectStandardError "$output/installed-errors.txt"
if ($result.ExitCode -ne 0) {
    Get-Content "$output/installed-errors.txt"
    throw "Installed runtime failed ($($result.ExitCode))."
}
& "$install/lib/veil/engine/python.exe" -I -B ./scripts/test-windows-release-pdf.py
"Installed runtime and both PDF checks passed for $env:GITHUB_SHA" |
    Add-Content "$output/installed-check.txt"

$candidate = "$env:RUNNER_TEMP/veil-candidate"
& (Join-Path $PSScriptRoot 'prepare-release-files.ps1') -PackageReport "$output/package-report.json" `
    -OutputDirectory $candidate
Copy-Item "$candidate/*-notices.zip" "$output/Veil-Notices.zip"
Copy-Item "$candidate/*-source.zip" "$output/Veil-Source.zip"
Copy-Item "$candidate/native-runtime-sha256.txt" $output
$runtime = "$install/lib/veil/engine"
foreach ($line in Get-Content "$output/native-runtime-sha256.txt") {
    $expected, $relative = $line -split '  ', 2
    if ((Get-FileHash -LiteralPath "$runtime/$relative").Hash -ne $expected) {
        throw "Installed binary mismatch at $relative"
    }
}
$sources = "$env:RUNNER_TEMP/veil-inputs/sources/Native-Sources"
$entries = @(Get-Content scripts/windows-pdf.lock | Where-Object { $_ -match '^[^#\s]+\.src\.' })
if (!$entries.Count) { throw 'Missing native source lock entries.' }
foreach ($line in $entries) {
    $name, $sha = $line -split '\s+'
    if ((Get-FileHash -LiteralPath "$sources/$name").Hash -ne $sha) {
        throw "Native source mismatch at $name"
    }
    "$sha  $name" | Add-Content "$output/native-sources-sha256.txt" -Encoding ascii
}
$files = 'Veil-Setup.exe', 'Veil-Source.zip', 'Veil-Notices.zip', 'package-report.json',
         'runtime-check.txt', 'installed-check.txt', 'native-runtime-sha256.txt', 'native-sources-sha256.txt'
$files | ForEach-Object {
    $digest = (Get-FileHash -LiteralPath "$output/$_").Hash.ToLowerInvariant()
    "$digest  $_"
} | Set-Content "$output/SHA256SUMS.txt" -Encoding ascii
