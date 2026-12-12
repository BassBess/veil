# Veil

A local-first, multilingual data anonymization and
pseudonymization desktop application.

## Technology Stack

- React + TypeScript — User Interface
- Tauri + Rust — Desktop Application and Core
- Python — PII Detection and Machine Learning
Download and install these five tools:

Tool

Download

Purpose

Git

https://git-scm.com/downloads/win

Download and update Veil

Python 3.12 (64-bit)

https://www.python.org/downloads/

Run the PII detection engine

Node.js LTS

https://nodejs.org/

Run the React frontend

Rust

https://rustup.rs/

Compile the Tauri backend

Visual Studio Build Tools

https://visualstudio.microsoft.com/visual-cpp-build-tools/

Compile native Windows applications

Important installation notes:

For Python, enable Add Python to PATH if the installer offers it.

For Visual Studio Build Tools, select Desktop development with C++ (including MSVC and the Windows SDK).

For Rust, use the default stable MSVC toolchain.

Windows also needs Microsoft Edge WebView2 Runtime, which is normally already installed.
## Status

Early development. The [Phase 3 report](docs/detection-intelligence-phase-3.md) records the detection changes and benchmark comparisons.
The [Phase 4 integration report](docs/phase4-model-integration.md) covers Veil Default, verified model variants, and matched regression results.
The [Phase 5 report](docs/phase5-semantic-correctness.md) covers occurrence review, document-local identity links, and semantic model evaluation.

## Model Library and Profiles

Install optional models from local files, Veil bundles, or public Hugging Face repositories.
Create a detection profile to choose its languages, components, and inference limits.
Model installation is explicit and detection runs locally.
See the [engine guide](docs/modular-privacy-engine.md) for setup and adapter development and the [Phase 2 notes](docs/core-engine-phase-2.md) for taxonomy, migration, and validation.

## NixOS desktop development

`nix develop` exposes the GTK and desktop GSettings schemas used by the native file dialogs.
On machines with WebKit rendering issues, use `nix develop .#nixos-x11` to select GTK's X11 backend and disable WebKit's dma-buf renderer for the development shell.

The NixOS x86_64 install tree uses the pinned Nix runtime and Bubblewrap workers. An optional experimental GLiNER CPU runtime can run alongside the default ONNX engine. See the installation, isolated Wayland smoke, and encrypted recovery instructions. [Packaging and recovery](docs/phase6-packaging-and-recovery.md) · [Phase 6.1 release gates](docs/phase6-1-foundation-closure.md)

## Multilingual detection

Select English, French, Spanish, or Arabic in **Document language** before
detecting. Choose the data categories to check and review suggestions before
processing. Automatically excluded suggestions remain inspectable. See [multilingual setup and limitations](docs/multilingual-detection.md)
for model installation on each computer and current language coverage.


## Local Vault sign-in

The persistent Vault uses SQLCipher. See the [database documentation](docs/database/ARCHITECTURE.md) for migration, recovery, and security details.

Anonymization works without a Vault or a model. Select **Review manually** to mark spans directly. Veil replaces reviewed occurrences with document-local tokens and keeps the result in the workspace until you export it. TXT, PDF and text-derived DOCX use the processed preview. For imported Word files, a separate formatting-preserving option can retain hidden source content. [Word export scope](docs/docx-export.md)
Pseudonymization requires an unlocked Vault to save reusable identity mappings,
processed document history, and originals for restoration. Existing history is
kept until explicitly cleared.

In **Vault → Document history**, open **View occurrences** to inspect the original spelling, category, token, and any confirmed document group for a newly saved document. Select occurrences to preview their restoration individually, including occurrences that share a token. The preview contains identifying text. **Restore original** returns the entire saved canonical text, including for older records. Restoration reproduces text as it entered Veil after import normalization. It cannot reconstruct the original file or recover aliases from an exported document alone. [Vault schema and recovery](docs/database/SCHEMA.md)

In Settings > Vault sign-in, choose one of three modes:

- **Windows Hello / macOS sign-in:** native identity verification each time the Vault is unlocked. Windows uses Hello PIN, fingerprint or face when configured. macOS uses Touch ID or the Mac login password. Cancelling or failing verification keeps the Vault locked.
- **Separate Vault passphrase:** a passphrase of at least 12 characters, independent of the operating-system login.
- **No extra Vault password:** automatic opening for the signed-in computer account.

Unlock the existing Vault before changing its mode, then click **Apply Vault setting**. Enabling system sign-in verifies it before saving the change. Removing an existing system sign-in requirement also requires verification. Existing no-extra-password Vaults retain their setting until changed.

All modes keep the Vault encrypted locally. Windows DPAPI and macOS Keychain protect the database key in account modes. In passphrase mode, Argon2id derives a separate key that wraps the database key. Native sign-in adds an application access check. The database key remains accessible through the underlying OS account mechanism. Veil never receives the OS password, PIN or biometric data.

System sign-in requires the OS authentication service to be available. If Windows Hello is not configured, set up a PIN in Windows Settings > Accounts > Sign-in options, or use a Vault passphrase. The macOS implementation requires validation on a Mac before release.

Reset and clear-data controls are in Settings. Resetting the entire Vault requires typing **RESET VAULT** and permanently removes its identities, mappings, rules and history. Exported documents and separate backups are unaffected.

See [unified setup and recovery](docs/UNIFIED.md).
