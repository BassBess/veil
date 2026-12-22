$ErrorActionPreference = "Stop"
$PSNativeCommandUseErrorActionPreference = $true

$repo = (Get-Location).Path
$out = Join-Path $repo "out"
$report = Join-Path $out "validation.txt"
$testRoot = Join-Path $env:RUNNER_TEMP "Veil essai été 文"
$exe = $null
$firewall = $null
$node = (Get-Command node.exe).Source
$env:PATH = "$env:SystemRoot\System32;$env:SystemRoot"
$env:ORT_DISABLE_TELEMETRY = "1"
$env:HF_HUB_OFFLINE = "1"
$env:TRANSFORMERS_OFFLINE = "1"

function Record($message) {
    $message | Tee-Object -FilePath $report -Append
}

function Expect-LaunchFailure($code) {
    $PSNativeCommandUseErrorActionPreference = $false
    $output = "" | & "$testRoot\Launch Veil.cmd" 2>&1
    if ($LASTEXITCODE -ne 1 -or ($output -join " ") -notmatch [Regex]::Escape($code)) {
        throw "Expected the launcher to report $code. Received $output"
    }
    Record "PASS launcher refused startup with $code."
}

function Launch-Preview {
    & "$testRoot\Launch Veil.cmd" | Tee-Object -FilePath $report -Append | Out-Host
    for ($attempt = 0; $attempt -lt 60; $attempt++) {
        $process = Get-Process Veil -ErrorAction SilentlyContinue | Where-Object { $_.Path -eq $nativeExe }
        if ($process -and $process.MainWindowHandle) {
            return $process
        }
        Start-Sleep -Milliseconds 500
    }
    throw "The extracted native process did not present a Windows window."
}

function Close-Preview($process) {
    if ($process.HasExited) { return }
    if (!$process.CloseMainWindow() -or !$process.WaitForExit(15000)) {
        $process | Stop-Process
        throw "The preview could not shut down normally for restart validation."
    }
}

function Test-WebView($scenario) {
    $PSNativeCommandUseErrorActionPreference = $false
    & $node "$repo\scripts\test-windows-gui.mjs" $port $exe.Id $testRoot $scenario |
        Tee-Object -FilePath $report -Append | Out-Host
    if ($LASTEXITCODE -eq 77 -and $scenario -eq "first") {
        Record "SKIP GUI interaction. The native window started, but the WebView2 debugging target was unavailable."
        return $false
    }
    if ($LASTEXITCODE -ne 0) {
        throw "Native WebView2 validation failed during $scenario."
    }
    return $true
}

try {
    Record "Veil Windows Full on GitHub-hosted Windows"
    Record "Source $((Get-Content "$out\source-revision.txt").Trim())"
    Record "Image $env:ImageOS $env:ImageVersion"
    Record "Archive $((Get-Content "$out\SHA256SUMS.txt").Trim())"
    if (Test-Path "$out\archive-layout.txt") {
        Get-Content "$out\archive-layout.txt" | ForEach-Object { Record $_ }
    }
    Expand-Archive -LiteralPath "$out\Veil-Preview-Windows-Full.zip" -DestinationPath $testRoot
    Record "PASS actual ZIP extracted with Windows Expand-Archive to a path with spaces and non-ASCII characters."
    $truncated = Join-Path $env:RUNNER_TEMP "Veil truncated fixture.zip"
    $inputZip = [IO.File]::OpenRead("$out\Veil-Preview-Windows-Full.zip")
    try {
        $header = [byte[]]::new(64)
        [void]$inputZip.Read($header, 0, $header.Length)
        [IO.File]::WriteAllBytes($truncated, $header)
    } finally { $inputZip.Dispose() }
    $rejected = $false
    try { Expand-Archive -LiteralPath $truncated -DestinationPath "$testRoot-truncated" }
    catch { $rejected = $true }
    if (!$rejected) { throw "Windows accepted a truncated ZIP." }
    Record "PASS Windows extraction rejected a truncated copy of the actual archive."
    $nativeExe = Join-Path $testRoot "Veil.exe"
    $python = Join-Path $testRoot "py\python.exe"
    $knownFolder = [Environment]::GetFolderPath([Environment+SpecialFolder]::ApplicationData)
    $appData = Join-Path $knownFolder (Get-Content "$testRoot\app-id.txt").Trim()
    if (Test-Path -LiteralPath $appData) {
        throw "Validation requires a disposable Windows runner account with fresh Veil app data."
    }
    $essential = "$testRoot\py\native\fonts.conf"
    Move-Item -LiteralPath $essential -Destination "$essential.test"
    try { Expect-LaunchFailure "VEIL-PACKAGE" }
    finally { Move-Item -LiteralPath "$essential.test" -Destination $essential }
    Move-Item -LiteralPath $python -Destination "$python.test"
    try { Expect-LaunchFailure "VEIL-PACKAGE" }
    finally { Move-Item -LiteralPath "$python.test" -Destination $python }

    $model = "$testRoot\m\nym-small\int8\model_int8.onnx"
    $artifact = [IO.File]::Open($model, "Open", "ReadWrite", "ReadWrite")
    try {
        $original = $artifact.ReadByte()
        $artifact.Position = 0
        $artifact.WriteByte($original -bxor 1)
        $artifact.Flush()
        $artifact.Dispose()
        Expect-LaunchFailure "VEIL-MODELS"
    } finally {
        $artifact.Dispose()
        $artifact = [IO.File]::OpenWrite($model)
        try { $artifact.WriteByte($original) }
        finally { $artifact.Dispose() }
    }
    if (Test-Path -LiteralPath $appData) {
        throw "Preflight failures touched the model catalog."
    }

    $firewall = New-NetFirewallRule -DisplayName "Veil preview test offline" -Direction Outbound -Action Block -Program $python
    $probe = Start-Process -FilePath $nativeExe -ArgumentList '--check-runtime' -Wait -PassThru
    if ($probe.ExitCode -ne 0) { throw 'The packaged runtime check failed.' }
    $json = Join-Path $testRoot 'runtime diagnostics.json'
    $probe = Start-Process -FilePath $nativeExe -ArgumentList @('--diagnostics', ('"' + $json + '"')) -Wait -PassThru
    if ($probe.ExitCode -ne 0) { throw 'The packaged diagnostic smoke failed.' }
    $diagnostics = Get-Content -LiteralPath $json -Raw | ConvertFrom-Json
    if ($diagnostics.runtime_layout -ne 'installed' -or !$diagnostics.engine.runtime.onnx_cpu -or
        $diagnostics.revision -ne (Get-Content "$out\source-revision.txt").Trim()) {
        throw 'The extracted runtime, ONNX CPU provider or source revision did not match.'
    }
    Record "PASS extracted runtime, installed diagnostics and disposable Vault history."
    $listener = [Net.Sockets.TcpListener]::new([Net.IPAddress]::Loopback, 0)
    $listener.Start()
    $port = $listener.LocalEndpoint.Port
    $listener.Stop()
    $env:WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS = "--remote-debugging-port=$port --remote-debugging-address=127.0.0.1"
    $exe = Launch-Preview
    Record "PASS fresh launch provisioned models and the extracted native executable created a Windows window."
    & $python -I -B -X utf8 "$repo\scripts\test-windows-engine.py" $testRoot $testRoot |
        Tee-Object -FilePath $report -Append
    & $python -I -B -X utf8 "$repo\scripts\test-windows-catalog.py" $testRoot "$testRoot\Catalogue essai" |
        Tee-Object -FilePath $report -Append
    & $python -I -B -X utf8 "$repo\scripts\test-windows-seed-models.py" 2>&1 |
        Tee-Object -FilePath $report -Append
    $gui = Test-WebView "first"
    Close-Preview $exe
    $exe = Launch-Preview
    Record "PASS actual Windows launcher and native window on repeat launch."
    if ($gui) {
        [void](Test-WebView "restart")
        foreach ($file in @("Protégé.docx", "Protégé.pdf")) {
            if (!(Test-Path -LiteralPath "$testRoot\$file") -or (Get-Item -LiteralPath "$testRoot\$file").Length -lt 500) {
                throw "Native export output is missing or incomplete."
            }
        }
    }
    Close-Preview $exe
    Record "Physical Windows hardware, Windows Hello and visual inspection were outside this run."
} catch {
    Record "FAIL $($_.Exception.Message)"
    throw
} finally {
    if ($exe) { $exe | Stop-Process -ErrorAction SilentlyContinue }
    if ($firewall) { Remove-NetFirewallRule -InputObject $firewall }
}
