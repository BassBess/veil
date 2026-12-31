# Veil

Veil is a local-first desktop app for reviewing and replacing personal information in documents. Use **Personal** mode on your own computer or **Office** mode to share documents and project-specific pseudonyms with authorized teammates on your local network.

## Download Veil

[![Download Veil for Windows](https://img.shields.io/badge/Download-Windows%20x64-0078D4?style=for-the-badge&logo=windows&logoColor=white)](https://github.com/BassBess/veil/releases/download/v1.0.1/Veil-Setup.exe)

**Version 1.0.1 · Windows x64 · 147 MB · Pre-release**

Free and open source under the AGPL-3.0 license.

[Release notes, checksums and source code](https://github.com/BassBess/veil/releases/tag/v1.0.1)

## Get started with Veil 1.0.1

Open the Windows x64 setup executable supplied with your build. It includes the Python runtime and both PDF export mechanisms.

| Setup choice | What happens |
| --- | --- |
| **Essential** | Start with manual review and set up automatic detection later. |
| **Ready to use (Recommended)** | Set up Standard detection on first launch for English, French, Spanish, and Arabic. A fresh setup downloads about 454 MB. |
| **Advanced** | Add an optional AI detector for English, French, and Spanish. Veil asks before downloading up to 2,305 MB on a fresh setup. Arabic uses Standard detection. |

[Windows installation guide in English and French](docs/WINDOWS_INSTALL.md) · [Windows build instructions](docs/OFFICE_PACKAGING.md) · [Build from source](#development)

## Personal mode

1. Open **Anonymize** or **Pseudonymize**. Paste text or import a TXT, PDF, DOCX, CSV, XLSX, or PPTX file. [Document support and PDF setup](docs/document-import.md)
2. Choose a document language and the data categories to check. Select **Detect** for suggestions or **Review manually** to mark sensitive text yourself. Check the suggestions and the whole processed copy before sharing.
3. **Anonymize** applies document-local placeholders. Export the result to keep a copy. **Pseudonymize** uses an unlocked Vault to save reusable project mappings and processed document history. Open **Vault → Document history** to preview permitted restorations. [Vault storage, sign-in, and recovery](docs/database/ARCHITECTURE.md)

Text-derived TXT, PDF, and DOCX exports use the reviewed preview. Windows setup also includes original-layout export for eligible PDFs. Formatting-preserving Word export can retain hidden source content. [Document and PDF import and export](docs/document-import.md) · [Word export scope](docs/docx-export.md)

## Office mode

Open **Office** and select **Create an Office** or **Start hosting**. On Windows, a host can share a **Join code** from **Team** and approve the employee’s device. The employee selects **Join with device code** and can use **Reconnect** with system sign-in after enrollment. Use a password invitation where needed. Both computers need access to the same local network.

In **Shared projects**, administrators can select **New shared project**, enter a name, and select **Create project**. The creator can upload and review immediately. Drop a document on **Upload document** or click to browse. Use **Team** to invite employees and **Manage access** in each project to grant permissions. Employees review and publish processed copies within their assignments. Project-scoped pseudonyms can be reused after an authorized user confirms a match. Personal data stays separate from Office storage.

[Office user guide](docs/OFFICE_USER_GUIDE.md) · [Security and permissions](docs/OFFICE_SECURITY.md) · [Acceptance results](docs/OFFICE_TEST_RESULTS.md)

## Automatic detection

Open **Settings → Automatic detection** to set up Standard or Advanced detection, switch between them, or manage a download. Veil reuses verified files and checks new files before activation. Use **Pause** to keep progress and **Resume download** to continue when you are back online. Inference runs on the computer processing the document. Manual review remains available while setup is incomplete.

Enable **Developer mode** in Settings to access the Model Library, custom inference profiles, and runtime diagnostics. Change the app’s display language under **Settings → Language**.

[Model and profile guide](docs/modular-privacy-engine.md) · [Language coverage](docs/multilingual-detection.md)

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

## Windows installation troubleshooting

- **Windows SmartScreen:** The current pre-release installer is unsigned, so Windows may display a security warning. Verify the installer checksum before proceeding.
- **WebView2:** An internet connection may be required during installation if Microsoft Edge WebView2 is not already installed.
- **First launch:** Ready to use and Advanced detection require additional model downloads.
- **Offline use:** Once the required models are installed, local document detection can operate without an internet connection.
- **Slow downloads:** Advanced detection requires additional runtime components and model files, so initial setup may take longer.


## PDF export compatibility

Veil provides two PDF export methods:

- **Original-layout PDF:** Preserves the original document layout when the PDF structure supports safe replacement.
- **PDF from reviewed text:** Generates a new PDF using the reviewed document content.

Eligible tagged PDFs can keep the page layout in a copy that loses accessibility tags, alternate text, links and attachments. Interactive or complex structures can still require a fresh PDF. Check images separately. A layout copy can retain sensitive information in graphics.

Scanned PDFs without an extractable text layer may require OCR before importing.


## Verify the Windows installer

Download `Veil-Setup.exe` and `SHA256SUMS.txt` from the same GitHub release.

On Windows, open PowerShell in the download directory:

```powershell
Get-FileHash .\Veil-Setup.exe -Algorithm SHA256
Get-Content .\SHA256SUMS.txt
```

On Linux, run:

```bash
sha256sum -c SHA256SUMS.txt
```

The calculated SHA-256 hash must match the published checksum. If it does not match, do not run the installer.

