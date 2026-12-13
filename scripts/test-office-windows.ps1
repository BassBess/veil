param(
    [string]$Python,
    [string]$NativeDllDirectory
)

$ErrorActionPreference = 'Stop'
$repo = (Resolve-Path -LiteralPath (Join-Path $PSScriptRoot '..')).Path
$engine = Join-Path $repo 'engines/python'
if (-not $Python) { $Python = Join-Path $engine '.venv/Scripts/python.exe' }
$pythonExe = (Resolve-Path -LiteralPath $Python).Path
$temporaryRoot = (Resolve-Path -LiteralPath ([IO.Path]::GetTempPath())).Path
$fixtureDirectory = Join-Path $temporaryRoot ('veil-office-validation-' + [Guid]::NewGuid().ToString('N'))
New-Item -ItemType Directory -Path $fixtureDirectory | Out-Null

$previousPython = $env:VEIL_DEV_PYTHON
$previousFixtures = $env:VEIL_OFFICE_FORMAT_FIXTURES
$previousDlls = $env:WEASYPRINT_DLL_DIRECTORIES
$previousFontConfig = $env:FONTCONFIG_FILE
$previousFontPath = $env:FONTCONFIG_PATH
try {
    $env:VEIL_DEV_PYTHON = $pythonExe
    $env:VEIL_OFFICE_FORMAT_FIXTURES = $fixtureDirectory
    if ($NativeDllDirectory) {
        $env:WEASYPRINT_DLL_DIRECTORIES = (Resolve-Path -LiteralPath $NativeDllDirectory).Path
        $fontConfig = Join-Path $env:WEASYPRINT_DLL_DIRECTORIES 'fonts.conf'
        if (Test-Path -LiteralPath $fontConfig -PathType Leaf) {
            $env:FONTCONFIG_FILE = $fontConfig
            $env:FONTCONFIG_PATH = $env:WEASYPRINT_DLL_DIRECTORIES
        }
    }
    Push-Location $engine
    try {
        @'
import os
from pathlib import Path
from docx import Document
from veil_engine.pdf_export import export_pdf

root = Path(os.environ["VEIL_OFFICE_FORMAT_FIXTURES"])
text = "Fictional format check"
(root / "fictional.pdf").write_bytes(export_pdf(text))
document = Document()
document.add_paragraph(text)
document.save(root / "fictional.docx")
'@ | & $pythonExe -E -s -B -X utf8 -
        if ($LASTEXITCODE -ne 0) { throw 'Could not create the fictional PDF and DOCX fixtures.' }
    } finally {
        Pop-Location
    }
    Push-Location (Join-Path $repo 'apps/desktop/src-tauri')
    try {
        $ErrorActionPreference = 'Continue'
        cargo test --locked --lib office::
        if ($LASTEXITCODE -ne 0) { throw 'The Office loopback suite failed.' }
        cargo test --locked --lib -- --ignored --test-threads=1 office_pdf_and_docx_through_real_tls authorized_office_snapshot_runs_through_local_engine_before_publication
        if ($LASTEXITCODE -ne 0) { throw 'The Office format or local detection check failed.' }
    } finally {
        $ErrorActionPreference = 'Stop'
        Pop-Location
    }
} finally {
    $env:VEIL_DEV_PYTHON = $previousPython
    $env:VEIL_OFFICE_FORMAT_FIXTURES = $previousFixtures
    $env:WEASYPRINT_DLL_DIRECTORIES = $previousDlls
    $env:FONTCONFIG_FILE = $previousFontConfig
    $env:FONTCONFIG_PATH = $previousFontPath
    $resolvedFixtures = (Resolve-Path -LiteralPath $fixtureDirectory).Path
    if ((Split-Path -Parent $resolvedFixtures) -eq $temporaryRoot -and
        (Split-Path -Leaf $resolvedFixtures) -match '^veil-office-validation-[0-9a-f]{32}$') {
        Remove-Item -LiteralPath $resolvedFixtures -Recurse -Force
    }
}
