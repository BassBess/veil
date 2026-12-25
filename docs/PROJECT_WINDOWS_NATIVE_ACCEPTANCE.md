# Veil Windows acceptance record

22 December 2026 · Windows x64 target · Local branch `fix/windows-native-readiness`

## Decision

**Windows capstone sign-off is blocked.** The new automated six-format cycle, Office loopback tests and runtime diagnostics exercised substantial application code on the available Mac. The first Windows rehearsal still needs a successful native build, a WebView2 session on the demonstration laptop and a repeatable offline run with the intended models. Keep a tested demonstration environment available until that rehearsal succeeds.

**Windows distribution is blocked.** No installer or Full ZIP was produced in this run. Require clean-account installation, launch, upgrade with existing disposable data, recovery and uninstall tests on the actual deliverables. Separate release gates remain for two-device Office, package provenance, signing and optional PDF licensing. No new Linux or macOS release claims follow from this run.

### Provenance and environment

- The clean checkout was on `main` at `827138244643a5dab2fced9dcfbe29ff350412f8`. After `git fetch origin`, the GitHub API reported PR 13 open and unmerged. The PR head and `origin/audit/cross-platform` both resolved to **`a59a3dea3f36f6cb539b8484d4c259516e5181b6`**. Created the dedicated branch there with `git switch --no-track -c fix/windows-native-readiness origin/audit/cross-platform`.
- Final implementation revision **`7c6b594bb410eb73c5167dca5c4724421afda087`**. The subsequent acceptance commit contains this report. Obtain its exact ID with `git log -1 --format=%H -- docs/PROJECT_WINDOWS_NATIVE_ACCEPTANCE.md` on the delivered branch. No push, merge, workflow dispatch or PR modification.
- **Windows version and architecture unobserved.** Target runner `windows-2025`, Rust `x86_64-pc-windows-msvc`. Actual host macOS 15.6.1 build 24G90 ARM64. UTM automation returned OSStatus -1743. No accessible Windows session, MSVC installation, Windows SDK, WebView2, Windows account or second test machine. The queued macOS job supplies no failure evidence.
- Rust 1.99.1, Python 3.12.16, Node 24.8.0, npm 11.6.0, Vite 8.3.7. The frontend ran in a disposable copy under a path containing spaces and accented characters. The engine used a virtual environment with system site packages disabled. An isolated overlay supplied Stanza 1.15.1 instead of the pre-existing 1.11.0. Existing model files were read in place. Disposable storage, fictional documents and temporary keys were used. OS key tests on this host may leave randomly named test entries in the macOS Keychain.
- Context included [cross-platform audit](PROJECT_CROSS_PLATFORM_AUDIT.md), [final implementation](PROJECT_AUDIT_FINAL_IMPLEMENTATION.md), [Office packaging](OFFICE_PACKAGING.md), [Full preview](windows-full-preview.md), [Tracer](TRACER_WINDOWS_AUDIT.md) and the corresponding source. Prior Linux and Windows results are historical evidence.

## Findings and changes by severity

1. **High, build blocker.** [Job 156886711505](https://github.com/BassBess/veil/actions/runs/50833536469/job/156886711505?pr=13) reported missing `Locale/Maketext/Simple.pm` and exit 2 during OpenSSL configuration. The raw log endpoint returned 403 here. The original workflow used Git Bash for Cargo. Inspection of locked `openssl-src 300.6.1+3.6.3` showed lookup in order of `OPENSSL_SRC_PERL`, `PERL`, then PATH. Git/MSYS Perl is consistent with the supplied include paths. The historical executable path is unconfirmed. Both jobs now run native PowerShell setup, print the candidates and chosen interpreter, require x64 MSWin32 Perl, import Locale::Maketext::Simple and related modules, probe NASM and check MSVC, linker, nmake and SDK tools. The setup prefers Strawberry, provisions missing tools only in hosted mode, exports both overrides and prepends native directories for make. OpenSSL provides a Text::Template fallback. The vendored SQLCipher and OpenSSL build remains mandatory. Require a clean job with successful Configure, compilation and encrypted Vault tests.
2. **High, worker lifecycle.** The previous spawn returned a running process to a separate thread before job assignment. A venv redirector could already have started the interpreter. This ordering was confirmed in source. Windows orphan behavior could not be observed here. Windows now starts with [CREATE_SUSPENDED](https://learn.microsoft.com/en-us/windows/win32/procthread/process-creation-flags) and CREATE_NO_WINDOW, configures and assigns the kill-on-close job, confirms the single suspended thread's owner and resumes it. Stable Rust lacks a public primary-thread accessor, so the code uses Tool Help with owned handles. Failure aborts startup. Unix process groups remain unchanged. The Windows test checks membership and waits on live process handles across nested Python launches, cancellation, timeouts and retries. Test abrupt parent death separately, especially the brief interval before assignment and accounts with restrictive outer jobs.
3. **Medium, inference comparison.** Reproduced identical snapshots after replacing exact-span fusion and Veil ranking with taxonomy-aware fusion and confidence ranking. Reports now identify built-in steps, defaults, last-run component decisions and model invocation flags, available ONNX providers, and pinned Tracer revision. Receipt checks and explicit SHA-256 verification are distinct. Tests cover different detectors, fusion, ranking, a category skip, private text suppression and same-size Tracer corruption. Unknown components and local model identities are generalized. Custom configurations can still differ. No model, threshold, ranking policy or tokenizer changed.
4. **Medium, fresh PDF verification.** The incorrect success for U+10FFFD reproduced with WeasyPrint 70.0. PyMuPDF showed the macOS .LastResort placeholder font. Extracted text matched despite the placeholder and there was no missing-glyph warning. Fresh rendering now rejects that font alongside missing glyphs. The previously failing Unicode test passes. The optional layout writer, scanned-page warnings and distribution exclusions remain intact.
5. **Medium, Office test race.** Two clients could preview the same next token. The second commit correctly rejected stale output. The test expected unconditional success and failed in the real TLS run. It now prepares both previews before racing commits, requires exactly one stale rejection, reconfirms and verifies distinct final tokens. Three consecutive focused runs passed. No publication or authorization rule changed.
6. **Medium, file handling and coverage.** Windows access and sharing errors at replacement now explain closing editors, checking permissions and saving elsewhere. New fixtures cover failed replacement, cleanup, retry and source aliases. A cross-platform integration fixture exercises the same document writers as the desktop. Windows CI adds guarded Rust selections, DPAPI, Python IPC, download cancellation, all six formats, runtime flags and optional layout tests. The restricted Full workflow checks both executable flags before launch.

### Changed files

| Commit | Files relative to the repository |
| --- | --- |
| 62219b8 | `engines/python/veil_engine/diagnostics.py`, `engines/python/tests/{test_diagnostics,test_tracer_install}.py`, `apps/desktop/src-tauri/src/diagnostics.rs`, `apps/desktop/src/{RuntimeDiagnostics.tsx,fr.json}` |
| 1046879 | `apps/desktop/src-tauri/Cargo.toml`, `src/{lib,process}.rs` under that crate |
| bfb8a48 | `apps/desktop/src-tauri/src/{docx,protection}.rs` |
| 7ee6b41 | `engines/python/veil_engine/pdf_export.py` |
| 5692263 | `apps/desktop/src-tauri/src/office/privacy_tests.rs` |
| fa42826 | `apps/desktop/src-tauri/src/docx.rs`, `src/docx/format_tests.rs` in that crate, `scripts/audit-format-fixtures.py` |
| f6e17d0 | `.github/workflows/{desktop-source,windows-full}.yml`, `scripts/setup/windows-build.ps1`, `scripts/{test-windows-source,test-windows-preview}.ps1`, `engines/python/requirements-test-windows-x86_64.lock`, `README.md`, `docs/OFFICE_PACKAGING.md` |
| 534ee0d | `apps/desktop/tests/documentWorkspace.browser.mjs` |
| 7c6b594 | `apps/desktop/src-tauri/src/engine.rs`, `engines/python/veil_engine/diagnostics.py` |
| Acceptance | `docs/PROJECT_WINDOWS_NATIVE_ACCEPTANCE.md` |

## Commands and evidence

The commands below use Bash notation. D denotes a fresh absolute scratch directory. The frontend used a tracked copy of apps/desktop, engines/python and scripts. For the host-only overlay, use an already provisioned project venv with PyTorch 2.15.0, language data, PyMuPDF 1.26.7 and the document dependencies. The three extra pins below use native Mac wheels. Windows should use the separate instructions below.

```bash
export HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 ORT_DISABLE_TELEMETRY=1 OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=2
export DYLD_FALLBACK_LIBRARY_PATH=/opt/homebrew/lib VEIL_BUILD_REVISION=$(git rev-parse HEAD)
export VEIL_DEV_PYTHON="$D/venv/bin/python" VEIL_OFFICE_FORMAT_FIXTURES="$D"
python3.12 -m venv "$D/venv"
grep '^stanza==' engines/python/requirements-test-linux-x86_64.lock > "$D/stanza.lock"
"$VEIL_DEV_PYTHON" -m pip install --no-deps --require-hashes -r "$D/stanza.lock"
printf '%s\n' "$PWD/engines/python/.venv/lib/python3.12/site-packages" > "$D/venv/lib/python3.12/site-packages/base.pth"
"$VEIL_DEV_PYTHON" -m pip install --only-binary=:all: orjson==3.13.0 platformdirs==4.14.9 udtools==0.2.9
"$VEIL_DEV_PYTHON" -m pip check
bash scripts/setup/check-source.sh
(cd apps/desktop && npm ci --no-audit --no-fund && npm exec -- tsc -b && npm run lint && node --test tests/*.test.mjs && npm run build)
(cd engines/python && "$VEIL_DEV_PYTHON" -m unittest discover -s tests -v)
(cd engines/python && PYTHONPATH=. "$VEIL_DEV_PYTHON" ../../scripts/test-export-formats.py base)
(cd engines/python && PYTHONPATH=. "$VEIL_DEV_PYTHON" ../../scripts/test-export-formats.py pdf-layout)
(cd engines/python && "$VEIL_DEV_PYTHON" - "$D" <<'PY'
import sys
from pathlib import Path
from docx import Document
from veil_engine.pdf_export import export_pdf
doc = Document()
doc.add_paragraph("Fictional format check")
doc.save(Path(sys.argv[1]) / "fictional.docx")
(Path(sys.argv[1]) / "fictional.pdf").write_bytes(export_pdf("Fictional format check"))
PY
)
manifest=apps/desktop/src-tauri/Cargo.toml
cargo test --offline --locked --manifest-path "$manifest" --lib -- --include-ignored --test-threads=2 --skip database::benchmark::compare_legacy_and_sqlcipher --skip database::tests::benchmark_exact_history_discovery --skip verified_v1_models_run_through_native_ipc
bash scripts/test-rust-selection.sh six_formats_through_ipc --offline --locked -- --ignored
bash scripts/test-rust-selection.sh shared_pseudonyms_and_restoration_work_across_independent_tls_clients --offline --locked
cargo clippy --offline --locked --manifest-path "$manifest" --all-targets
cargo run --locked --offline --manifest-path "$manifest" --bin app -- --diagnostics "$D/diagnostics.json"
actionlint
git diff --check a59a3de HEAD
```

- Clean frontend install, TypeScript, lint, **50/50** Node tests, production build and indexed source checks passed. Vite flagged a 588.50 kB chunk. An initial partial scratch copy lacked entities.json and failed type checking. Including the tracked engine fixed the harness.
- Python initially selected 298 with three sandbox loopback errors, two legacy Arabic errors, one missing-glyph failure and seven skips. After allowing local sockets, installing the pinned Stanza overlay and fixing font validation, **293 passed, seven Linux-only lifecycle skips** out of 300. All 15 multilingual tests passed. Guarded exports passed **22 base and 30 layout** with zero skips. These are overlapping selections.
- Initial sandbox Rust selection had 113 passes, 20 failures and 17 ignored. OS key storage and loopback access were blocked. With access and fictional inputs, 144 of 147 passed. Two legacy Arabic fixtures and concurrent publication failed. After correction 147 passed. The final run including the new six-format test passed **148 of 148** with three filters. Ran the two timing fixtures separately with `cargo test --offline --locked --manifest-path "$manifest" --lib -- --ignored --test-threads=1 --nocapture compare_legacy_and_sqlcipher benchmark_exact_history_discovery`. Both passed. Search across 100 records of about 480 kB took 3.26 s and selected lookup took 69 ms. The separate real-model IPC test passed, bringing total coverage to **151 distinct host Rust tests**. Windows and Linux cfg-only tests were outside that binary.
- Clippy completed with warnings (one build script, 15 library and 18 library test including duplicates). Actionlint 1.7.12 passed. A syntax parser accepted both new PowerShell scripts. It flagged pre-existing constructs elsewhere including nested .NET type syntax. PowerShell execution remains outstanding.
- `rustup target add x86_64-pc-windows-msvc` succeeded. A scratch Cargo crate referenced the actual process.rs by path with serde_json, tempfile and windows-sys 0.61.2 using Foundation, Security, Threading, JobObjects and Diagnostics_ToolHelp. `cargo clippy --offline --tests --target x86_64-pc-windows-msvc -- -D warnings` passed there. This checks Windows types only.
- `VEIL_TEST_FIREFOX="$D/browser/Firefox.app/Contents/MacOS/firefox" bash scripts/test-desktop-browser.sh` passed both mock-IPC workflows on headless Firefox 162.0.2 (including settings at 850 and 1180 pixels). A temporary Python subprocess timeout wrapper supplied the missing `timeout` command on this host. The first run failed waiting for undo. The test sent Ctrl-Z on macOS. It now uses Command-Z and Command-Shift-Z there, retaining Ctrl-Z and Ctrl-Y on Windows and Linux. The second run and lint passed.

### Native application and artifact boundary

The Mac debug executable ran with the CLI above. The JSON reported application 0.1.0, development layout, Python ARM64, local Python audit hook, legacy en/fr/es/ar available, ONNX 1.23.2, ONNX Runtime 1.32.0, tokenizers 0.23.3, CPU/CoreML/Azure providers available, GLiNER and Tracer absent. The disposable catalog reported no active profile and legacy fallback. Engine, fictional detection, Vault reopen, TXT, CSV, DOCX and PDF were all true. A second invocation at the same path returned 2 with identical file hash. Checked the report for fixture text and path markers. No Windows diagnostic report was generated.

The six-format IPC test used a directory containing spaces, accents and CJK characters, two identical email spans, a model-free profile and the first span approved. Each output contained the same bracketed token and untouched second address. It checked source bytes, re-imported the saved file, compared the history projection, reopened the SQLCipher Vault and recovered exact text for each record. Independent checks used UTF-8, csv.reader, python-docx, openpyxl, slide XML and pypdf. TXT input included BOM/CRLF. The PPTX fixture is a minimal XML package. PDF in this cycle was freshly rendered. The separate optional tests exercised original-layout redaction, reflow, overflow, hyperlinks, glyph checks, preview, extraction divergence and unsupported scripts. No native Office rendering, WebView2 dialogs or pixel-level acceptance is implied.

Real local TLS clients exercised role checks, device approval and revocation, reconnect, review, publication, restoration and PDF/DOCX transfer. Backup and migration fixtures used isolated storage. The tests ran on one Mac. They give no evidence about Windows Firewall, DPAPI, Windows Hello or physical LAN interoperability.

### Models and comparison procedure

The installed-model language test exercised legacy English, French, Spanish and Arabic. The Windows base lock supplies the ONNX stack, **not** all optional legacy models. Default v1 uses horizon-small at `a20835db9e671267b21a2951f5bf2c76e4901708` and nym-small at `4348999cd3c2e20c49615e9af7c6bbb45b64cd85`, contextual candidates and classifier, taxonomy-aware fusion and Veil ranking. The separate Arabic preset uses horizon-small and nym-base. The English, French and Spanish language presets share Tracer at `d25c16f2e57e321f6d2527715c01df9112f956f5`. The isolated Tracer runtime targets Linux and Windows x64. For current Advanced setup, see the [Veil 1.0.0 installation guide](WINDOWS_INSTALL.md). The transfer and corruption fixtures covered those failure paths independently of the live runtime.

All nine files in the two local built-in bundles, including weights and tokenizers, matched the pinned sizes and SHA-256 values. Used only these assets as read-only inputs to `copy_pinned`, `verify_bundle` and `provision` from scripts/windows-seed-models.py, with a fresh bundle and catalog in the scratch directory. No existing profile, model or Vault was changed. With VEIL_PHASE7_TEST_CATALOG set to that new catalog, `bash scripts/test-rust-selection.sh verified_v1_models_run_through_native_ipc --offline --locked -- --ignored` verified the recommended recipe, both model calls, expected person/email spans, offsets and both diagnostic checksums. In a separate Python session with the offline hook enabled, two scans each on short en/fr/es/ar inputs yielded one person and one email with identical spans per pair. A 4,528-character English case found the final email twice. Both steps reported model calls. A custom profile remained active across engine/store reopen and switching back to Default succeeded. `PYTHONPATH=engines/python "$VEIL_DEV_PYTHON" scripts/test-windows-seed-models.py -v` passed all six synthetic seed and recovery tests.

A fresh download without a job ID was interrupted. Retried in an empty disposable store with stable job IDs. Horizon encountered two further interruptions before verification succeeded. Nym succeeded on the first resumable attempt. Both downloaded variants passed verification, offline IPC and the same five repeated input checks. The two catalogs produced identical spans and identical final engine snapshots. Comparison exposed a built-in span-reconciliation step labeled custom. Added the fixed pipeline identifier and a regression requiring both model calls and no unidentified steps for Default v1. Repeated the IPC test, both sets of scans and Python discovery successfully.

The following provisioning command requires network access and about 454 MB of model files. Use a fresh directory each time. Resume an interrupted transfer with the same directory and job IDs.

```bash
export VEIL_PHASE7_TEST_CATALOG="$D/models"
(cd engines/python && "$VEIL_DEV_PYTHON" - "$VEIL_PHASE7_TEST_CATALOG" <<'PYTHON'
import sys
from veil_engine.default_recipe import MODELS
from veil_engine.model_download import download
from veil_engine.model_library import VERIFIED_MODELS, source_url
from veil_engine.model_store import Store
with Store(sys.argv[1]) as store:
    for number, variant in enumerate(MODELS, 1):
        download(store, source_url(VERIFIED_MODELS[variant]), True,
                 lambda: None, lambda *_: None, job_id=str(number)*32)
PYTHON
)
bash scripts/test-rust-selection.sh verified_v1_models_run_through_native_ipc --offline --locked -- --ignored
```

For independent replay, append ` Contact morgan@example.org.` to each prefix below. Use PERSON and EMAIL_ADDRESS only. The coordinates are half-open Unicode scalar ranges. These fictional examples measure reproducibility, not precision on the lecture.

| Language and prefix | Person | Email |
| --- | --- | --- |
| en — Jean Martin lives in London. | 0–11 | 37–55 |
| fr — René Martin habite à Paris. | 0–11 | 36–54 |
| es — María García vive en Madrid. | 0–12 | 37–55 |
| ar — يعيش محمد أحمد في بيروت. | 5–14 | 33–51 |
| en — `Fictional public course. ` repeated 180 times, including the trailing space | none | 4509–4527 |

For a repeatable comparison, open the same fictional bytes on both machines. Start with the workshop passage in [the comparison procedure](PROJECT_CROSS_PLATFORM_AUDIT.md#fictional-smoke-and-report-comparison). Preserve BOM, CRLF and Unicode composition in the shared input. Compare the extracted text locally, including table structure for Personal and the text-only Office projection. Match the UI mode, enabled categories, saved rules, profile, language, decoder settings, runtime versions, model digests and budget. Capture Settings → Developer mode → Runtime diagnostics with full verification immediately after each cold and warm run. Compare actual component decisions, model calls and occurrence coordinates before interpreting score differences. Record cancellations and incomplete runs separately. No comparable historical laptop reports or lecture projections exist here. The discrepancy remains unexplained.

## Reproduction on Windows x64

1. In a fresh non-administrator test account, use a short local path with spaces and accents such as `C:\work\Veil été`. Record `Get-ComputerInfo -Property WindowsProductName,OsBuildNumber,OsArchitecture` and the WebView2 runtime version. Install the [README prerequisites](../README.md#development). Install UCRT64 Pango from MSYS2 in its own shell. Use native PowerShell 7.4+ at the repository root for the README setup, frontend install and `npm.cmd exec -- tauri dev`. Set the toolchain, build revision and PDF environment again in new sessions. A stale absolute VEIL_DEV_PYTHON can override the debug venv. Check it or remove the override in the test shell.
2. To reproduce the Perl discrepancy, compare `type -a perl` and `perl -MLocale::Maketext::Simple -e 1` in Git Bash with `Get-Command perl.exe -All` and `./scripts/setup/windows-build.ps1` in PowerShell. Require the latter to print native x64 Perl and working NASM, cl, link, nmake, rc and mt. For a cold build set CARGO_TARGET_DIR to a new short directory. Keep SQLCipher and vendored OpenSSL enabled. A managed machine that refuses job assignment must fail startup explicitly.
3. From the root in the prepared session use the following commands. The source script requires the repository venv and runs the CLI checks in fresh storage. Use the optional wheel only in a disposable development environment after base validation. Keep standard packaging inputs separate.

```powershell
$ErrorActionPreference = 'Stop'
$PSNativeCommandUseErrorActionPreference = $true
./scripts/setup/windows-build.ps1
$env:VEIL_BUILD_REVISION = git rev-parse HEAD
$env:WEASYPRINT_DLL_DIRECTORIES = 'C:\msys64\ucrt64\bin'
$env:FONTCONFIG_FILE = (Resolve-Path scripts/windows/fonts.conf).Path
$python = (Resolve-Path engines/python/.venv/Scripts/python.exe).Path
& $python -I scripts/setup/check-runtime-pins.py engines/python/requirements-windows-x86_64.lock
./scripts/test-windows-source.ps1
Push-Location engines/python
$env:PYTHONPATH = '.;tests'
& $python -X utf8 ../../scripts/test-export-formats.py base
& $python -X utf8 -m unittest -v test_diagnostics.DiagnosticsTests test_tracer_install.TracerInstallationTests test_runtime_pins.RuntimePinTests
& $python -I -m pip install --only-binary=:all: --require-hashes -r requirements-test-windows-x86_64.lock
& $python -X utf8 ../../scripts/test-export-formats.py pdf-layout
Pop-Location
```

4. Install, verify and explicitly activate Default v1. Repeat the IPC model check only with a disposable catalog as described in the [provisioning guide](PROJECT_CROSS_PLATFORM_AUDIT.md#provision-the-isolated-native-default-v1-fixture). For Tracer run `npm.cmd run setup:tracer` in apps/desktop, verify the shared pack, switch languages, cancel mid-scan and rescan after restarting. With the English legacy recognizer installed run `./scripts/test-office-windows.ps1 -NativeDllDirectory $env:WEASYPRINT_DLL_DIRECTORIES` for the additional Office cases. The runner's guarded selections are independent of that optional recognizer.
5. Review the matrix below with the actual desktop. Keep the evidence local. Never reset a personal or team database to repeat a check.

### Packaging attempts and blockers

```bash
engines/python/.venv/bin/python -I -m pip --isolated download --no-deps --platform win_amd64 --python-version 312 --implementation cp --abi cp312 --only-binary=:all: --require-hashes -d "$D/wheels" -r engines/python/requirements-windows-x86_64.lock -r engines/python/requirements-test-windows-x86_64.lock
cargo build --locked --manifest-path apps/desktop/src-tauri/Cargo.toml --target x86_64-pc-windows-msvc --release --features tauri/custom-protocol --bin app
```

After a connection interruption, retrying the same command downloaded **85 base wheels plus one test-only PyMuPDF wheel** with matching hashes. An independent read of each wheel METADATA found all 85 required base versions and no unsatisfied dependencies under Windows AMD64 CPython 3.12 markers. This verifies artifact availability and declared dependencies only. Importing the Windows extensions, resolving DLLs and running pip check still require Windows.

The offline cross-build first lacked jiff-tzdb 0.1.9. Retrying online reached ring 0.17.14 and stopped in ring-core/check.h at missing `assert.h` for the MSVC target. This Mac has neither Windows CRT headers nor the MSVC/SDK tools. The Windows OpenSSL result remains unknown. Neither NSIS nor PowerShell packaging could run here.

On Windows use a trusted CPython 3.12 x64 private tree with the hash-locked base packages, native Pango DLLs, fonts.conf and notices per [Office packaging](OFFICE_PACKAGING.md). Use a new output directory. Tracer provisioning needs build-time network access. For the Full build use a clean disposable runner with no pre-existing app data and fresh staging/output paths. The restricted preview workflow retains its repository and branch gates. It must not run on a personal account with application data.

```powershell
./scripts/package-office-windows.ps1 -RuntimeDirectory 'C:\build-inputs\python-runtime' -NoticesDirectory 'C:\build-inputs\notices' -OutputDirectory 'C:\build-output\Veil test' -OfflineWebView
$app = 'C:\build-output\Veil test\portable\Veil.exe'
$json = Join-Path $env:TEMP ("Veil " + [guid]::NewGuid() + ".json")
(Start-Process $app -ArgumentList '--check-runtime' -Wait -PassThru).ExitCode
(Start-Process $app -ArgumentList @('--diagnostics', ('"' + $json + '"')) -Wait -PassThru).ExitCode
Get-Content -LiteralPath $json

# Full preview in a separate, prepared checkout using the default target directory
Push-Location apps/desktop
npm.cmd ci
npm.cmd run build
Push-Location src-tauri
cargo build --locked --release --features tauri/custom-protocol --bin app
Pop-Location
Pop-Location
./scripts/package-windows-preview.ps1
./scripts/test-windows-preview.ps1
```

Require both exit codes to be zero and inspect the smoke fields. Repeat outside the repository with the installed app.exe and extracted Full Veil.exe, using no developer venv or ambient Python. Inspect validation.txt for WebView2 skips. The installed runtime resolves beside the executable under lib/veil/engine, the older bin layout uses its parent and Full uses py. Validate the current-user upgrade against the existing disposable application namespace, including model storage, exact history and linked projects. Record package hashes, size and uninstall behavior. Test a clean offline restart with required models already installed.

## Windows acceptance matrix

No row has Windows-native evidence from this session. **Automated** means automated coverage on the host. **Partial** combines source review and narrower checks. **Blocked** means the required environment was unavailable. **Failed** identifies an observed build failure. The last column is the Windows acceptance work still required.

| Area | Status | Evidence and remaining Windows check |
| --- | --- | --- |
| Development setup | Partial | Actionlint and preflight review. Run clean x64 clone under a Unicode path, verify selected Perl, SDK and clean vendored OpenSSL + SQLCipher build. |
| Desktop startup | Blocked | Start Tauri dev twice with WebView2. Verify native window, permissions, dialogs, drag and drop, open saved file and graceful exit. |
| Python runtime | Partial | Validate clean locked installation with pip check, private DLLs, no global packages, runtime pins and both executable probes. |
| Default v1 | Partial | Verify both exact variants and both model invocations on Windows with matched categories, language and fixture bytes. |
| Tracer | Partial | Synthetic interruption, receipt and activation failures covered. Verify CPU runtime, all pack files, real scans beyond 4,096 tokens, cancellation and switch back. |
| Language profiles | Partial | Host legacy tests passed in four languages. Exercise English, French, Spanish, Arabic and multilingual presets in both modes, including missing assets and unsupported language errors. |
| TXT | Automated | Verify BOM, CRLF, Arabic editing and equal repeated mentions through the Windows picker and re-import. |
| CSV | Automated | Inspect quoted multiline records, widths, empty rows, BOM and formula-like recovery warnings in a Windows reader. |
| DOCX | Automated | Reopen in Word and inspect split runs, links, headers, footers, merged cells and untouched content. |
| XLSX | Automated | Reopen in Excel and check formula recalculation, rich text, multiline values, styles, links and chartsheet indexes. |
| PPTX | Automated | XML assertions only. Use a complete PowerPoint deck with notes, images, tables, links and shapes. Check retained-content warning and rendering. |
| PDF fresh | Automated | Exercise native Pango with accents, RTL, missing glyphs and long labels. Reopen in an independent viewer. |
| Original-layout PDF | Partial | Optional tests passed on host. Check both absent and present backend, preview vs saved file, navigation, zoom, pan, repeated requests, diagrams, scanned warnings and exact-match limitations. |
| Detection review | Automated | Verify manual edits, opposite choices on repeats, Unicode selection, stale results, rescan and cancellation in WebView2. |
| Anonymization | Automated | Check selected-only changes and anonymous placeholder presentation for all six formats. |
| Pseudonymization | Automated | Check linked mentions, homonyms, long edited aliases, stable reuse, brackets and unchanged internal representation. |
| Export and filesystem | Partial | Run Windows hard-link, alias and locked-handle tests. Exercise real Office locks, drive/slash aliases, reparse points, reserved names, ACLs, UNC and long paths. Verify prior contents survive errors. |
| Vault | Automated | Disposable passphrase tests passed. Test Windows DPAPI, Hello, wrong user, wrong password, locking, simultaneous access and project isolation. |
| History | Automated | Check per-record and project deletion, linked mappings and exact restore after restart. |
| Restoration | Automated | Re-import and compare all outputs. Verify exact history versus current mapping, ambiguous and unknown tokens, changed files, locked access and cross-project denial. |
| Office | Partial | Real loopback on one host. Follow the LAN procedure below with two devices and Windows Firewall enabled. |
| Localization and accessibility | Partial | Run English/French at minimum size and 100–200% scale. Check scrolling, shortcuts, focus, screen reader, IME, clipboard and mixed-DPI drop. |
| Settings | Automated | Reopen application, verify profile, category and language persistence plus a fresh private report. |
| Cancellation | Partial | MSVC compile check only for job tests. Inspect repeated scans, deadlines, Tracer and early cancellation, open pipes, CPU, memory and stale progress. |
| Restart | Partial | Exercise worker crash, force-close during detection, relaunch, no descendants and next scan on Windows. |
| Recovery | Partial | Interrupt writes and downloads using a disposable account. Check migration rollback, backup, device re-enrollment, locks and safe retry. |
| Windows release binary | Failed | Host cross-build lacks target C headers. Run on Windows with native toolchain and retain clean build evidence. |
| Installer | Blocked | Produce and install NSIS as a standard user. Verify offline WebView option, clean launch, upgrade, retention and uninstall. |
| Full portable | Blocked | Produce ZIP and verify extraction, hash, CRT, seed repair, restricted PATH, both CLI flags and actual WebView2 interaction. |
| Offline operation | Partial | Repeat model, document, Vault and restoration workflow disconnected after setup on each installed artifact. |

### Two-device Office and final release gates

On a trusted private IPv4 network use a Windows host and a separate Windows employee, then repeat with a Linux password client. Use only the intended private interface and approved network permissions. Leave firewall protections enabled. Pair using a fresh invitation, enroll and approve the Windows device, grant separate projects and verify inaccessible originals stay hidden. Review on the employee, compare the host-generated preview and publish. Interrupt before and after commit, reconnect and retry with the same request. Require one receipt, one revision and consistent aliases. Restart both sides, revoke permissions, reject stale previews and verify restored backup access after roster review and re-enrollment. Record host/client versions and outcomes without secrets or document text.

For the capstone, prioritize the clean Windows job, an offline native rehearsal with fictional material, actual reader checks and a cancellation/restart cycle. Require the LAN test before presenting Office across devices. For distribution also require the installed lifecycle, privacy and retained-content review, signing decision, complete notices and supported update path. Non-blocking follow-ups include the existing Clippy warnings, bundle size warning and a separate macOS packaging plan. The historical Linux-only R13C replay and Linux namespace fixtures were unavailable here. Existing Linux workflow jobs are unchanged.
