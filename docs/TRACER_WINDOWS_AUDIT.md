# Windows Tracer audit

Audited `50471df` on Windows x64 with Veil's private CPython 3.12. The audits use fictional text, disposable catalogs, and an unbundled Windows executable. No installer was built.

## Recommendation

Keep Tracer optional in Veil Lite. Keep the existing Python and ONNX runtime, Veil Default v1, and all Personal and Office workflows in the base package. Selecting an English, French, or Spanish Tracer profile should show the download size and an explicit install action. Install one verified runtime and one model pack per compatible version in app-managed user storage. Reuse them across all three profiles and upgrades. Also accept a verified local bundle for offline provisioning.

The current runtime loader assumes the add-on lives under `sys.prefix`, so a user-data add-on needs an explicit runtime path shared by the engine and its worker. Keep the worker separate from Default v1 and verify compatibility and file integrity before marking the add-on ready. Use a fixed, hash-verified Windows dependency manifest. The current setup pins Torch and Transformers but resolves other packages from live indexes. [Runtime loader](../engines/python/veil_engine/tracer_runtime.py) · [Runtime setup](../scripts/setup/tracer-runtime.py)

## Startup and storage

| Item | Measured size |
| --- | ---: |
| Existing pre-Tracer Windows Office setup | 138,793,297 bytes |
| Existing pre-Tracer portable application | 503,766,205 bytes |
| Audit copy of the private Python runtime before adding Tracer | 480,720,651 bytes |
| Pinned Tracer model pack, all five artifacts | 1,203,735,744 bytes |
| Windows x64 CPU Torch wheel alone, as reported by pip | 619.4 MB |

The unbundled Windows audit app opened in 824 ms without the Tracer add-on. Its native runtime check passed for the local engine, PDF and DOCX round trips, Office TLS on loopback, and encrypted storage. Default v1 activated with verified local Horizon and Nym models and detected a fictional email with the Python network guard active. Selecting a Tracer profile with the add-on absent returned `model_unavailable` and left Default v1 available. The normal engine did not import Torch during that status check. This is one machine and one launch. There is no measured installer size for the current Tracer-inclusive source.

Normal Windows startup uses the staged runtime and does not run pip. The source development launcher runs Tracer setup before Vite. The Office installer staging script and the Windows Full build script provision Tracer during packaging, even if the user will never select a Tracer profile. [Development command](../apps/desktop/package.json) · [Office package staging](../scripts/package-office-windows.ps1) · [Windows Full staging](../scripts/package-windows-preview.ps1)

## Availability, transfer and reuse findings

- Readiness can be wrong. Matching Torch and Transformers metadata alone makes the runtime appear ready, and five empty files with the expected names make the model pack appear ready. The worker checks artifact hashes and imports at activation. Show the same meaningful readiness in the UI and preserve a usable profile when activation fails. [Runtime readiness](../engines/python/veil_engine/tracer_runtime.py) · [Model readiness](../engines/python/veil_engine/language_pack.py)
- Tracer has a separate transfer path. An interrupted fixture discarded its staging files, and retry fetched the already downloaded file again. A direct reinstall also fetched all artifacts even with a complete verified pack already in place. The pinned model endpoint returned HTTP 206 for a bounded byte-range request. Reuse the ordinary resumable download mechanism for the trained weights and other artifacts, then verify the whole pack before publication. [Tracer installer](../engines/python/veil_engine/language_pack.py) · [Ordinary resumable download](../engines/python/veil_engine/model_download.py)
- On fresh staging, setup deliberately uses pip's `--ignore-installed`. It installs a separate dependency set and can pick up copies of packages already available in the base engine. The Office staging allowlist also omits the top-level Tracer runtime from the input runtime, so a fresh staging run does not copy that existing add-on. Pip can reuse cached wheel bytes, so a reinstall does not establish that every wheel was downloaded again. [Setup logic](../scripts/setup/tracer-runtime.py) · [Office staging allowlist](../scripts/package-office-windows.ps1) · [pip install reference](https://pip.pypa.io/en/stable/cli/pip_install/#cmdoption-I)

## Test status and resuming the audit

The 43 frontend tests and 25 targeted Python tests passed. The model interruption and false-readiness checks used fixtures, and the byte-range check used the real pinned endpoint. The real CPU-wheel download was interrupted. Pip logged an attempt to resume at 153.4 MB and this audit observed about 170 MB before stopping it. That demonstrates reuse inside the active pip invocation. Reuse across a fresh setup invocation was not verified.

The complete Windows Tracer runtime and verified model were not installed during this audit. Installed Tracer runtime size, startup with the add-on, offline activation, and a real scan spanning more than 4,096 tokens remain pending. The current source's final installer size remains unmeasured by design.

The ignored audit files are under `apps/desktop/src-tauri/target/veil-tracer-audit-50471df`. `runtime-install.log` records the dependency transfer. `fixture_checks.py` contains the small interruption and readiness tests. After staging a full, verified model in `audit-pack-catalog/veil-tracer-79` and a full add-on in `python/tracer-runtime`, set `VEIL_TRACER_AUDIT` to the audit directory and run its private `python.exe -I -B -u native_engine_checks.py tracer` with the script's full path. The fixture checks activation, a short scan, a long scan with a fictional email at the end, and worker cleanup when switching away.
