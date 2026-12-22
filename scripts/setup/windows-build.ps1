# Run in the PowerShell session that will build Veil. Only CI installs missing tools.
param([switch]$HostedRunner)
$ErrorActionPreference = 'Stop'
if ($env:OS -ne 'Windows_NT') { throw 'Run this check in native Windows PowerShell.' }

$perl = 'C:\Strawberry\perl\bin\perl.exe'
Write-Host "Initial Perl candidates: $((Get-Command perl.exe -All -ErrorAction SilentlyContinue).Source -join ', ')"
if ($HostedRunner -and !(Test-Path -LiteralPath $perl)) {
    choco install strawberryperl --yes --no-progress
    if ($LASTEXITCODE) { throw 'Strawberry Perl installation failed.' }
}
if (!(Test-Path -LiteralPath $perl)) {
    $perl = (Get-Command perl.exe -CommandType Application).Source
}
# openssl-src calls Configure directly. Generated makefiles may also invoke perl.
& $perl -MConfig -MLocale::Maketext::Simple -MFindBin -MFile::Spec -MFile::Path -MIPC::Cmd -e 'die unless $^O eq q(MSWin32) && $Config{ptrsize} == 8; print qq($^X $^V $Config{archname}\n)'
if ($LASTEXITCODE) { throw 'Install native x64 Strawberry Perl with the required OpenSSL modules.' }
$env:OPENSSL_SRC_PERL = $perl
$env:PERL = $perl

$nasmDir = Join-Path $env:ProgramFiles 'NASM'
if ($HostedRunner -and !(Get-Command nasm.exe -ErrorAction SilentlyContinue) -and
    !(Test-Path -LiteralPath "$nasmDir\nasm.exe")) {
    choco install nasm --yes --no-progress
    if ($LASTEXITCODE) { throw 'NASM installation failed.' }
}
if (!(Test-Path -LiteralPath "$nasmDir\nasm.exe")) {
    $nasmDir = Split-Path (Get-Command nasm.exe -CommandType Application).Source
}
$perlDir = Split-Path $perl
$env:PATH = "$perlDir;$nasmDir;$env:PATH"
nasm.exe -v
if ($LASTEXITCODE) { throw 'Could not run NASM.' }

$vswhere = "${env:ProgramFiles(x86)}\Microsoft Visual Studio\Installer\vswhere.exe"
$vs = & $vswhere -latest -products '*' -requires Microsoft.VisualStudio.Component.VC.Tools.x86.x64 -property installationPath
if (!$vs) { throw 'Install Visual Studio Build Tools with Desktop development with C++.' }
# Probe in a child shell so developer environment changes do not leak into packaging.
$probe = Join-Path $vs 'Common7\Tools\VsDevCmd.bat'
& cmd.exe /d /c "call `"$probe`" -no_logo -arch=x64 -host_arch=x64 && where cl.exe && where link.exe && where nmake.exe && where rc.exe && where mt.exe"
if ($LASTEXITCODE) { throw 'Check the x64 MSVC compiler, nmake and Windows SDK installation.' }
if ($HostedRunner) {
    "OPENSSL_SRC_PERL=$perl", "PERL=$perl" | Add-Content -LiteralPath $env:GITHUB_ENV -Encoding utf8
    $perlDir, $nasmDir | Add-Content -LiteralPath $env:GITHUB_PATH -Encoding utf8
}
