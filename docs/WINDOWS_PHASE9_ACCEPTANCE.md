# Windows installer acceptance, phases 7–9

Acceptance started from `b15907d1330d011b42beaa4dfe464312a2bcf390` on `release/veil-windows`. Tests ran on Windows 11 Pro x64, build 26300. The review build uses `org.veilapp.windowsrelease.review` to isolate application data. A disposable installation directory with a space and an accented character was used for the reinstall rehearsal.

## Installer

- Worktree-relative path `out/veil-windows-phase9/Veil-Setup.exe`.
- Installer size 159,410,647 bytes (159.41 MB). The staged portable tree is 559,290,706 bytes.
- SHA-256 `2d65dc8bf8cd87c63cd63982a83fbfa99dd509d747be58a5d94a758bbe0c0855`.
- Windows Authenticode reported `NotSigned`.
- The package includes the private Python runtime and both PDF backends. It excludes model weights and the optional Tracer runtime. WebView2 is reused when already installed. The setup bootstrapper needs a connection if WebView2 is absent.

## Installed application

- **Essential in French passed.** The native installer wrote the correct choice and language. Advanced was disabled. The installed WebView2 app displayed the welcome screen and the download size, then dismissed onboarding without a transfer when **Configurer plus tard** was selected.
- **Ready to use with a verified cache passed.** A second native reinstall selected Ready to use. The copied standard model catalog had no active profile. First launch activated the recommended profile, loaded both pinned models and left no download ticket. A real detection request found the fictional email, and worker diagnostics confirmed that both models executed. The test used offline inference flags and an unavailable external proxy. The laptop's network was left enabled.
- **Packaged runtime passed.** `--check-runtime` exited successfully when run outside the checkout with a system-only PATH and invalid developer Python and PDF environment paths. The installed private Python runtime generated fresh and original-layout PDFs. An independent reader reopened both on disk, found both replacement tokens and unrelated text, and confirmed the name and email were absent from the extracted text and metadata. The original-layout output preserved the page dimensions. This check exercised the bridge and file output. Native Save dialog interaction remains an open manual check.
- **Existing Vault data and settings survived reinstall.** The earlier review build created and restored a disposable pseudonymized record. The new review build restored the exact source after both install choices. The second reinstall retained the existing French preference and the 50 MB import limit. The installed app switched to English and showed Automatic detection in both languages. Both installers identify as version 0.1.0.
- **Office landing passed in English and French.** The packaged app kept the English preference after restart. The Create and Join actions appeared in English and again after switching back to French. Full collaboration ran separately in Windows loopback tests.
- **Default uninstall passed.** The registered review uninstaller removed the application, setup marker and uninstall registration. SHA-256 checks confirmed that the disposable Vault, catalog and cached model files remained byte-for-byte identical.

The local build prerequisites included x64 MSVC, Windows SDK 10.0.26100.0, Strawberry Perl and NASM. The initial local prerequisite probe needed the Visual Studio Installer directory on the build shell's PATH so that `VsDevCmd` could resolve `vswhere.exe`. This was a shell change for the build.

## Automated evidence

| Area | Result | Coverage |
| --- | --- | --- |
| Production frontend | PASS | TypeScript and Vite build. Vite warned about the size of the main JavaScript chunk. |
| Provisioning and translations | PASS | 7 focused frontend tests. Covered cached activation, download and repair ordering, pause and resume, cancellation, and language preference. |
| Model transfer and repair | PASS | 15 Windows Python tests with small local payloads. Covered socket loss, saved checkpoints, ignored or invalid Range requests, hash and revision verification, cache reuse, corruption and failed or cancelled repair. |
| Six-format processing | PASS | Windows Rust-to-Python tests exercised TXT, CSV, DOCX, XLSX, PPTX and PDF with fictional fixtures. The test independently reopened structured exports and checked preservation and restoration. This exercised the native backend bridge. |
| Office | PASS | Independent Windows desktop states and TLS clients over loopback exercised hosting, connection and reconnect, uploads, concurrent revisions, role enforcement and session revocation, shared mappings and restoration. An actual two-laptop session remains outstanding. |
| Worker recovery | PASS | The Windows worker tests covered download cancellation and cleanup of child processes on cancellation and timeout. |

The combined native Rust selection finished with 10 passed and 0 failed. The Python test selection was `test_model*.py`. The desktop test command is `node --experimental-strip-types --test tests/provisionDetection.test.mjs tests/i18n.test.mjs` from `apps/desktop` on Node 22.

## Manual acceptance

These checks are **NOT TESTED** until confirmed by a manual tester.

1. On a clean standard Windows account with no Python, Node or build tools, run setup in French, choose **Essentiel**, and launch Veil. Confirm that the welcome screen shows a size in MB and that **Configurer plus tard** takes you to a usable document screen.
2. Repeat with **Ready to use** on the clean account. Pause the download partway through, quit and reopen Veil, then resume. Repeat after disconnecting and reconnecting Wi-Fi. Progress should recover without activating an incomplete configuration. Cancel and retry with disposable data.
3. With verified models, disconnect Wi-Fi. Import the fictional test documents, run Detect, accept one identifier and reject another. Export and independently reopen each result, including **Original layout** for PDF. The accepted replacement should be present, the rejected occurrence intact, and the source file unchanged. Pseudonymize and check restoration after restart.
4. Install over an earlier version with a different version number. Check for retained settings, models and fictional Vault records. Uninstall with the default keep-data option. Confirm that the program is removed and that the preserved data can be opened after reinstall.
5. On two physical devices, create a disposable Office, request enrollment using its code, approve the request on the host, and reconnect after locking the employee device. Check that an assigned project is available and an unassigned project stays inaccessible. Revoke the device and verify that its next request is rejected.

## Distribution

This is a private acceptance build. Outstanding checks include a clean Windows account, first-time WebView2 provisioning, the English Essential welcome on first launch, a live full-size model download through the packaged app, a versioned upgrade, native Save dialogs, Windows Hello reconnect, physical LAN testing, and code signing. Windows was kept connected during the offline-runtime checks. No public release was created.
