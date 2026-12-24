# Windows setup design review

23 December 2026 · Windows x64. The dedicated branch `release/veil-windows` started at `35b8eb9`, which already included the agreed GNU AGPLv3 license and the team's current Windows and Office changes.

| Milestone | Evidence |
| --- | --- |
| 0. Repository preparation | Fetched `origin/main`, checked a clean working tree, reviewed the Windows acceptance reports and Office architecture, and created the release branch. |
| 1. License and PDF | Updated the licensing and source instructions and pinned the official Artifex PyMuPDF Lite 2.3 Windows x64 wheel. Its `pymupdf` 2.3 module loads MuPDF 1.28.7. Thirty PDF layout tests and five runtime pin checks passed. The bridge test reopened the actual output using pypdf, verified the approved name was removed from the edited page and metadata, checked the unchanged page and unrelated text, and confirmed the original media box. |
| 2. Single installer | Staged the private Windows interpreter, ONNX and the native PDF runtime. The staged runtime passed both PDF outputs through the real local bridge and an independent reader. The review installer uses a separate identifier, application path and registry name. |
| 3. Installer design | The native NSIS page compiled with English and French and was inspected in both languages. Ready to use is selected initially and Advanced is disabled. The standard catalog totals 454,022,330 bytes for its two pinned model bundles. The wizard displays decimal MB rounded to the nearest MB. |

The cached standard model cards match the locked revisions and declare Apache-2.0 for Horizon Small and MIT for Nym Small. Horizon includes a standalone license. Nym's cached card names mmBERT-small as its base model, and the cache has no standalone Nym license file. Review and preserve the relevant Nym and base-model notices before redistributing weights. Both models are outside this installer.

The original checkout had Vite 8.3.5 while the lock specified 8.3.7. The release command now rejects dependency version mismatches. The lock-verified production build uses an isolated Git worktree and a clean `npm ci --offline` tree.

## Local review artifact

| Item | Measurement |
| --- | --- |
| Installer | `out/veil-windows-review/Veil-Setup.exe` from `512a6e266d1be0aa57fa2ef2cd5b4a53f9f73eda` |
| Setup download | 159,386,876 bytes, displayed as 159 MB |
| Staged app and private runtime | 559,278,842 bytes, before models, settings or shared WebView2 |
| Additional standard downloads when all model files are missing | 454,022,330 bytes, displayed as 454 MB |
| SHA-256 | `1c4a5e4260eb25ecf1f2ee554c62310b263b4f1caaaa2868870b54ccfa87e9f7` |

The artifact is an unsigned review build. It uses the Microsoft WebView2 bootstrapper if needed. The portable app payload measurement is separate from an installed-disk measurement on a clean Windows account.

The exact installer hash matched the package report. 7-Zip extracted the NSIS archive successfully into a path containing spaces and an accented character. The extracted Windows application passed `--check-runtime` with a system-only PATH and deliberately invalid ambient Python and Pango paths. Its private interpreter repeated the fresh and original-layout PDF bridge tests successfully. All output PDFs were reopened with pypdf. The English and French screenshots in `out/veil-windows-review` show this exact installer before installation.

## Review the design

1. Open the local `Veil-Setup.exe` review artifact.
2. Select English or French, continue to the installation options, and check the Veil header, three choices, descriptions and sizes.
3. Select Essential, then Ready to use. Advanced should stay disabled. Use **Back** to inspect the previous page and return.
4. Use **Cancel** if you only want to review the design. The preview saves the chosen setup mode on installation. Its text directs users to enable detection in Veil while first-launch provisioning is pending.

## Resume after design approval

See the [Phase 4–6 provisioning review](WINDOWS_PROVISIONING_REVIEW.md) for the implementation and current verification. The artifact described above remains the Phase 3 design build.

Start with Phase 4 on `release/veil-windows`. Use `veil-setup.ini` in the installation directory as the hand-off from the wizard. Treat it as an installation preference and activate detection only after the existing downloader and runtime checks verify the models. Keep Essential usable offline with manual review. Reuse the existing resumable verified downloads in the React/Rust/Python flow. Preserve already-installed models and current configurations across upgrades. Keep Advanced disabled until native Windows verification succeeds.

The public release still needs clean-account installation, upgrade and uninstall tests, packaged end-to-end acceptance, verified source and redistributable notices, and a signing decision. No public release was created.
