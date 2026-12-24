# Veil

Veil is a local-first desktop app for reviewing and replacing personal information in documents. Use **Personal** mode on your own computer or **Office** mode to share documents and project-specific pseudonyms with authorized teammates on your local network.

## Get started

- **Windows installer.** Open the setup executable supplied with your build. Choose Ready to use for automatic detection setup or Essential to set it up later. The installer includes Python and the PDF libraries. [Installation guide in English and French](docs/WINDOWS_INSTALL.md) · [Windows build instructions](docs/OFFICE_PACKAGING.md)
- **Windows Full portable preview.** Extract the whole ZIP and run `Launch Veil.cmd`. Its first launch registers the bundled models and sets up the recommended profile for a fresh catalog. [Portable preview instructions](docs/windows-full-preview.md)
- **From source.** See [Development](#development) for the toolchain and launch commands.

## Personal mode

1. Open **Anonymize** or **Pseudonymize**. Paste text or import a TXT, PDF, DOCX, CSV, XLSX, or PPTX file. [Document support and PDF setup](docs/document-import.md)
2. Choose a document language and the data categories to check. Select **Detect** for suggestions or **Review manually** to mark sensitive text yourself. Check the suggestions and the whole processed copy before sharing.
3. **Anonymize** applies document-local placeholders. Export the result to keep a copy. **Pseudonymize** uses an unlocked Vault to save reusable project mappings and processed document history. Open **Vault → Document history** to preview permitted restorations. [Vault storage, sign-in, and recovery](docs/database/ARCHITECTURE.md)

Text-derived TXT, PDF, and DOCX exports use the reviewed preview. Formatting-preserving Word export can retain hidden source content. [Word export scope](docs/docx-export.md)

## Office mode

Choose **Office → Create an Office** to host or **Join an Office** to use an invitation or sign in. For two computers on the same local network, the host selects **Devices on my local network** and shares the invitation message through a trusted channel. Employees can paste the full message into **Office invitation** to fill in both codes.

In **Shared projects**, administrators can select **New shared project**, enter a name, and select **Create project**. The creator can upload and review immediately. Drop a document on **Upload document** or click to browse. Use **Team** to invite employees and **Manage access** in each project to grant permissions. Employees review and publish processed copies within their assignments. Project-scoped pseudonyms can be reused after an authorized user confirms a match. Personal data stays separate from Office storage.

[Office user guide](docs/OFFICE_USER_GUIDE.md) · [Security and permissions](docs/OFFICE_SECURITY.md) · [Acceptance results](docs/OFFICE_TEST_RESULTS.md)

## Models and inference

Open **Settings → Inference → Model Library** to see which models are installed, import verified local copies, or download available models. In **Profiles**, install or select the recommended **Veil Default v1** with **Horizon Small INT8** and **Nym Small INT8**, then activate it. Use the **Inference settings** link beside the document input for quick access.

Inference runs on the computer processing the document. English, French, Spanish, and Arabic are available as document language choices, with coverage depending on the active profile and installed components. Manual review remains available without models.

In the Model Library, choose **Pause** to keep unfinished progress. After a connection loss or app restart, choose **Resume download** when you are online again. Veil continues files that have a known checksum and support resuming. If a file cannot be safely resumed, Veil downloads that file again. **Cancel download** clears the unfinished files for that download.

[Model and profile guide](docs/modular-privacy-engine.md) · [Language coverage](docs/multilingual-detection.md)

## Latest interface updates

- The Vault door opens on the sign-in screen, pauses briefly, then the Projects view slides into place. Locking closes the door. Veil follows the system reduced-motion setting.
- To rename or delete a Personal project, select it in the Vault. **Rename** and **Delete** appear beside its name for projects you created.
- Anonymize and Pseudonymize use italic helper notes, with clear warnings and instructions. Each Data categories group opens straight to its checkboxes.
- A short mouse click signals successful detection, anonymization, or pseudonymization. Model downloads show progress and sizes in MB.
- **Help** has a question-mark icon in the main navigation. Illustrated instructions show the controls for hosting and joining. Leaving Help returns you to the current Office view.
- Use **Projects → …** to open **All documents**. Select a filename for history or **Review** for the latest revision.

## Development

The desktop uses React and TypeScript, Tauri and Rust, and a private Python engine. For Windows x64 install Python 3.12 x64 with the Python launcher, Node.js 24, Rustup, Visual Studio Build Tools with Desktop development with C++ (x64 MSVC and Windows SDK), WebView2, Strawberry Perl x64 and NASM. Use the standard Strawberry and NASM install locations or put their native executables first on PATH. Git Bash Perl can lack modules required by vendored OpenSSL.

For fresh PDF output install MSYS2 and run `pacman -S --needed mingw-w64-ucrt-x86_64-pango` in its UCRT64 shell. Adjust the DLL directory below for a nonstandard location. Keep MSYS2's tools off the build PATH.

From a clean checkout in PowerShell 7.4 or newer, run these commands in the same session.

```powershell
$ErrorActionPreference = 'Stop'
$PSNativeCommandUseErrorActionPreference = $true
./scripts/setup/windows-build.ps1
rustup toolchain install 1.99.1-x86_64-pc-windows-msvc
$env:RUSTUP_TOOLCHAIN = '1.99.1-x86_64-pc-windows-msvc'
$env:VEIL_BUILD_REVISION = git rev-parse HEAD
$env:WEASYPRINT_DLL_DIRECTORIES = 'C:\msys64\ucrt64\bin'
$env:FONTCONFIG_FILE = (Resolve-Path scripts/windows/fonts.conf).Path
py -3.12 -m venv engines/python/.venv
engines/python/.venv/Scripts/python.exe -m pip install --only-binary=:all: --require-hashes -r engines/python/requirements-windows-x86_64.lock
engines/python/.venv/Scripts/python.exe -I -m pip check
engines/python/.venv/Scripts/python.exe -I scripts/setup/check-runtime-pins.py engines/python/requirements-windows-x86_64.lock
Set-Location apps/desktop
npm.cmd ci
npm.cmd exec -- tauri dev
```

The basic development environment supports fresh PDF rendering. For original-layout export on Windows, install the wheel in the [Windows PDF release lock](engines/python/requirements-pdf-release-windows-x86_64.lock) using pip's `--require-hashes` option. The Windows setup runtime includes both export paths. Veil offers original-layout export for supported documents and offers a fresh PDF when the original layout is unsupported. See the [Windows packaging instructions](docs/OFFICE_PACKAGING.md).

For Linux x86_64, `nix develop` provides the pinned toolchain and `bash scripts/setup/bootstrap.sh` prepares the engine and runs the core checks. The alternative `nix develop .#nixos-x11` is available for WebKit rendering issues. [Linux setup and research](docs/UNIFIED.md) · [NixOS packaging](docs/phase6-packaging-and-recovery.md) · [Detection research](research/phase7/REPRODUCE.md)

Use **Settings → Developer mode → Runtime diagnostics** to compare Python dependencies, the active profile and catalog model integrity across machines. For steps to check a fresh installation, use the [cross-platform audit and acceptance guide](docs/PROJECT_CROSS_PLATFORM_AUDIT.md).

## License

Copyright © the Veil contributors. Veil is available under the [GNU Affero General Public License, version 3](LICENSE). Bundled components and downloaded models retain their own licenses. The exact build revision and instructions for obtaining corresponding source belong with every release binary. See the [Windows distribution notices and source instructions](docs/WINDOWS_DISTRIBUTION.md).
