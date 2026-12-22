# Run from the repository root in PowerShell 7 after scripts/setup/windows-build.ps1.
$ErrorActionPreference = 'Stop'
$PSNativeCommandUseErrorActionPreference = $true
$manifest = 'apps/desktop/src-tauri/Cargo.toml'
$env:VEIL_DEV_PYTHON = (Resolve-Path -LiteralPath 'engines/python/.venv/Scripts/python.exe').Path

function Test-RustFixture([string]$Filter, [switch]$Ignored) {
    $options = if ($Ignored) { @('--ignored') } else { @() }
    cargo test --locked --manifest-path $manifest --lib $Filter '--' @options | Tee-Object -Variable lines | Out-Host
    if ($LASTEXITCODE -or !($lines -match '^test result: ok\. [1-9][0-9]* passed;')) {
        throw "Required Rust fixture did not pass: $Filter"
    }
}

Test-RustFixture destination_identity
Test-RustFixture windows_locked_destination
Test-RustFixture delete_one_history_record
Test-RustFixture publication_preview_tests
Test-RustFixture windows_packaged_python_resolves
Test-RustFixture windows_job_closes
Test-RustFixture windows_venv_descendants -Ignored
Test-RustFixture windows_user_key_roundtrip
Test-RustFixture shared_pseudonyms_and_restoration_work_across_independent_tls_clients
Test-RustFixture cancelled_source_fetch
Test-RustFixture active_profile_is_used_through_ipc -Ignored
Test-RustFixture affiliated_role_profile_returns -Ignored
Test-RustFixture spreadsheet_review_flows -Ignored
Test-RustFixture six_formats_through_ipc -Ignored
Test-RustFixture cancel_clears_the_saved_transfer -Ignored

$report = Join-Path $env:TEMP ("Veil été " + [guid]::NewGuid() + ".json")
cargo run --locked --manifest-path $manifest --bin app '--' '--check-runtime'
cargo run --locked --manifest-path $manifest --bin app '--' '--diagnostics' $report
$diagnostics = Get-Content -LiteralPath $report -Raw | ConvertFrom-Json
if ($diagnostics.platform -ne 'windows' -or !$diagnostics.engine.runtime.onnx_cpu -or
    !$diagnostics.smoke.vault_history_reopen -or !$diagnostics.smoke.fictional_core_detection) {
    throw 'Windows diagnostic checks did not pass.'
}
$diagnostics.smoke | Format-List
