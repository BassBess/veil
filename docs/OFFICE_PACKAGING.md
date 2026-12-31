# Veil Office Windows packaging

## Runtime and first launch

The Windows release expects its private runtime at `lib/veil/engine/python.exe` beside the installed desktop executable. The portable preview layout with the executable in `bin` also resolves to `lib/veil/engine/python.exe`. Development still uses the project virtual environment or an explicitly configured debug interpreter. The packaged bridge loads Pango and its DLL dependencies from `lib/veil/engine/native`, and uses its `fonts.conf` when supplied. [Tauri resource locations](https://v2.tauri.app/reference/javascript/api/namespacepath/#resourcedir) · [WeasyPrint Windows dependencies](https://doc.courtbouillon.org/weasyprint/v70.0/first_steps.html#windows)

A lightweight package can provide the application and its runtimes with an empty model library. **Open inference setup** explains why detection is unavailable for the current language and keeps manual review available. **Settings → Inference → Profiles** offers the two pinned **Veil Default v1** model downloads and an explicit activation action. The existing model import also accepts a verified local copy. Installed model artifacts are shared by profiles.

## Reference preview

The existing `%LOCALAPPDATA%\VeilPreviewBuild54c16cb` was read as a reference. It uses the portable executable layout, private CPython, an included native font stack and verified Horizon Small and Nym Small model seeds. The tracked resolver and readiness controls work independently of the preview location. No preview files or models belong in Git.

## Build a Windows x64 setup executable

Follow the [Windows development prerequisites](../README.md#development) and run `./scripts/setup/windows-build.ps1` from the repository root in the same PowerShell session before packaging. Use a Windows Rust/MSVC build environment with the desktop npm dependencies installed and a trusted private CPython runtime containing the project’s Windows Python packages, the CPU ONNX stack, and Pango DLLs. Use a runtime directory with `python.exe`, `DLLs`, `Lib/site-packages`, and `native`. The script stages a fresh copy, overlays tracked Veil engine modules, checks package imports, and builds a current-user Tauri NSIS installer. It keeps the runtime and notice files inside the package and generates a size and SHA-256 report.

Prepare CPython 3.12 x64 from the Windows base wheel lock in `engines/python/requirements-windows-x86_64.lock`. Prepare the base from hash-verified wheels. Keep the separate [PDF release wheel](../engines/python/requirements-pdf-release-windows-x86_64.lock) in a local wheel directory. Setup installs it into a fresh staging copy with hash checking and verifies both locks. The packed runtime supports fresh rendering and original-layout export for eligible PDFs. [Windows distribution notices](WINDOWS_DISTRIBUTION.md)

Download the [upstream Tauri 2.12.4 NSIS template](https://raw.githubusercontent.com/tauri-apps/tauri/tauri-cli-v2.12.4/crates/tauri-bundler/src/bundle/windows/nsis/installer.nsi) once and pass its local path. The script verifies its SHA-256 before adding Veil’s custom page and preserves Tauri’s existing install and uninstall pages. The generated header uses Veil’s icon and Archivo Black brand font.

```powershell
.\scripts\package-office-windows.ps1 `
  -RuntimeDirectory C:\build-inputs\python-runtime `
  -PdfWheelDirectory C:\build-inputs\wheels `
  -NsisTemplate C:\build-inputs\tauri-2.12.4-installer.nsi `
  -NoticesDirectory C:\build-inputs\notices `
  -OutputDirectory C:\build-output\Veil-Review `
  -ReviewBuild
```

The installer uses the Windows WebView2 runtime when present and downloads the bootstrapper when needed. Add `-OfflineWebView` to embed the offline WebView2 installer. Model weights are kept outside the install payload. The installed app includes Personal and Office, its private Python runtime, ONNX, and both PDF export paths. [Tauri Windows installation modes](https://v2.tauri.app/distribute/windows-installer/)

The output is `Veil-Setup.exe` with a staged portable copy and a byte count and SHA-256 report. The payload excludes the optional Tracer runtime. Use `-StageOnly` to verify the private runtime and both PDF exports before compilation. Use `-ReviewBuild` for design and acceptance on an existing Windows machine. It uses separate install paths, registry keys and app data. The separate historical Full ZIP workflow keeps its own requirements.

The unsigned installer and portable copy have separate executable digests. Tauri 2.12.4 embeds the NSIS bundle marker while building Setup, then restores the marker in Cargo's `app.exe`. The report records the portable digest and derives the installed digest from Cargo output with the pinned NSIS marker substitution. The hosted installation check verifies both digests and then exercises the installed runtime. Revalidate the derivation when updating Tauri or introducing signing.

The production identifier is `org.veilapp.desktop`, preserving the existing `%APPDATA%\com.tauri.dev` directory for the Vault, Office storage and model catalog. The design review uses `org.veilapp.windowsrelease.review`.

The bilingual page defaults to **Ready to use**, and shows the setup and model download sizes in MB. **Advanced** is an optional download that requires consent at first launch. Its size estimate covers the Advanced files and any missing Standard files. The wizard records the selection and language in `veil-setup.ini` alongside the app. After **Ready to use**, Veil checks for verified detection files on first launch and downloads any missing files. **Essential** opens a welcome screen where users can enable automatic detection or defer setup and review documents manually. Users can manage automatic detection later in Settings.

For a production-identity build, prepare the private review files from its package report:

```powershell
.\scripts\windows\prepare-release-files.ps1 `
  -PackageReport C:\build-output\Veil\package-report.json `
  -OutputDirectory C:\build-output\Veil-Release
```

This verifies the setup digest, archives the exact compiled Veil revision, collects the shipped notices and wheel licenses, and writes SHA-256 manifests. Check the remaining redistribution requirements before publication. [Source and notices](WINDOWS_DISTRIBUTION.md)

Run `Veil.exe --check-runtime` from the portable folder or `app.exe --check-runtime` from the installed files. The check uses temporary fictional data to exercise the embedded Python engine, reopen freshly rendered PDF and DOCX files, and sign in to a short-lived loopback Office host. Keep the portable folder intact beside `Veil.exe`.

## Verified Windows x64 build

The local unsigned setup executable is `apps/desktop/src-tauri/target/veil-office-windows-0.1.0/Veil-Office-Setup.exe`. It is **138,793,297 bytes (132.36 MiB)**. The portable application payload is **503,766,205 bytes (480.43 MiB)** before shared WebView2 and downloaded models.

SHA-256

```text
11125a0c3b6cb169a539759fb48dc422e39982242ffffc371b6a5b0ceb98bc7f
```

The release build completed and the final NSIS archive passed 7-Zip extraction. Its application payload matched the measured portable size. Running the extracted `app.exe --check-runtime` passed with the PATH restricted to Windows system directories and deliberately invalid ambient Python and Pango paths. The setup wizard, an installed upgrade and native file dialogs remain manual checks. The earlier preview directory was used read-only as a source for the runtime and notices.
