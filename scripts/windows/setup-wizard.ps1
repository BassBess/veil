function New-VeilSetupWizard(
    [string]$Repository,
    [string]$OutputDirectory,
    [string]$UpstreamTemplate,
    [long]$AdvancedBytes
) {
    $templateFile = (Resolve-Path -LiteralPath $UpstreamTemplate).Path
    $expected = 'D00089D3B1A2C4A30D7B6E098079100CB8F25E980F84D4515ACA4597B95E967D'
    if ((Get-FileHash -LiteralPath $templateFile -Algorithm SHA256).Hash -ne $expected) {
        throw 'Supply the original Tauri CLI 2.12.4 NSIS template from the Windows build guide.'
    }
    $template = [IO.File]::ReadAllText($templateFile)
    foreach ($marker in @('!insertmacro MUI_PAGE_INSTFILES', '!insertmacro MUI_RESERVEFILE_LANGDLL')) {
        if ($template.IndexOf($marker) -lt 0 -or $template.IndexOf($marker) -ne $template.LastIndexOf($marker)) {
            throw "The verified NSIS template changed its installer page markers."
        }
    }
    $template = $template.Replace('!insertmacro MUI_PAGE_INSTFILES',
        "Page custom VeilChoiceCreate VeilChoiceLeave`n!insertmacro MUI_PAGE_INSTFILES")
    $template = $template.Replace('!insertmacro MUI_RESERVEFILE_LANGDLL',
        "!insertmacro VEIL_SETUP_LANGUAGES`n!insertmacro MUI_RESERVEFILE_LANGDLL")
    $templatePath = Join-Path $OutputDirectory 'Veil-installer.nsi'
    [IO.File]::WriteAllText($templatePath, $template, [Text.UTF8Encoding]::new($false))

    $catalog = Get-Content -LiteralPath (Join-Path $Repository 'engines/python/veil_engine/verified-models.json') -Encoding utf8 -Raw | ConvertFrom-Json
    $modelBytes = 0L
    foreach ($model in @('horizon-small', 'nym-small')) {
        if (!$catalog.$model.sizes) { throw "The catalog has no download sizes for $model." }
        $modelBytes += ($catalog.$model.sizes.PSObject.Properties.Value | Measure-Object -Sum).Sum
    }
    $modelMB = [Math]::Round($modelBytes / 1000000, [MidpointRounding]::AwayFromZero)
    $hooksPath = Join-Path $OutputDirectory 'Veil-installer-hooks.nsh'
    $hooks = [IO.File]::ReadAllText((Join-Path $Repository 'scripts/windows/veil-setup.nsh'))
    $advancedMB = [Math]::Ceiling(($modelBytes + $AdvancedBytes) / 1000000)
    $include = "!define VEIL_STANDARD_MB $modelMB`n!define VEIL_ADVANCED_MB $advancedMB`n$hooks"
    [IO.File]::WriteAllText($hooksPath, $include, [Text.UTF8Encoding]::new($true))

    $headerPath = Join-Path $OutputDirectory 'Veil-installer-header.bmp'
    $iconPath = Join-Path $Repository 'apps/desktop/src-tauri/icons/128x128.png'
    $fontPath = Join-Path $Repository 'apps/desktop/src/assets/fonts/ArchivoBlack-Regular.ttf'
    Add-Type -AssemblyName System.Drawing
    $bitmap = [Drawing.Bitmap]::new(150, 57)
    $graphics = [Drawing.Graphics]::FromImage($bitmap)
    $icon = [Drawing.Image]::FromFile($iconPath)
    $fonts = [Drawing.Text.PrivateFontCollection]::new()
    $fonts.AddFontFile($fontPath)
    $wordmarkFont = [Drawing.Font]::new($fonts.Families[0], 20, [Drawing.GraphicsUnit]::Pixel)
    try {
        $graphics.Clear([Drawing.Color]::FromArgb(25, 43, 70))
        $graphics.InterpolationMode = [Drawing.Drawing2D.InterpolationMode]::HighQualityBicubic
        $graphics.TextRenderingHint = [Drawing.Text.TextRenderingHint]::AntiAliasGridFit
        $graphics.DrawImage($icon, 13, 9, 39, 39)
        $graphics.DrawString('VEIL', $wordmarkFont, [Drawing.Brushes]::White, 59, 16)
        $bitmap.Save($headerPath, [Drawing.Imaging.ImageFormat]::Bmp)
    } finally {
        $wordmarkFont.Dispose()
        $fonts.Dispose()
        $icon.Dispose()
        $graphics.Dispose()
        $bitmap.Dispose()
    }
    return @{
        template = $templatePath
        installerHooks = $hooksPath
        headerImage = $headerPath
        installerIcon = (Join-Path $Repository 'apps/desktop/src-tauri/icons/icon.ico')
        installMode = 'currentUser'
        compression = 'zlib'
        languages = @('English', 'French')
        displayLanguageSelector = $true
    }
}
