# Veil native Windows acceptance

22 December 2026 · Windows x64 · `test/windows-native-acceptance`

## Decision

**Capstone:** Default v1 and the six-format document engine passed on the Windows laptop. The native WebView2 window and Unicode-path import also passed. Rehearse the intended demo with the base installer and preprovisioned models. For Advanced setup, see the [Veil 1.0.0 installation guide](WINDOWS_INSTALL.md). Rehearse two-laptop Office on the intended devices.

**Public distribution:** Pending. The Full ZIP, a clean-account installer lifecycle, signing and SmartScreen handling, offline operation with the network physically disconnected, and live Office sign-in and collaboration need acceptance. The optional original-layout PDF backend remains a separate development capability, subject to the existing distribution restrictions.

## Revision and environment

- Fetched integrated `origin/main` at `4ad480debf80617619d1868733b2a17daa80128e`. Confirmed `a59a3de` and `33426de` are ancestors. Created the acceptance branch from that revision. The GUI harness fix is `5ad9d06` and the final implementation revision is `be5e5c5`. Use `git log -1 --format=%H -- docs/PROJECT_WINDOWS_FINAL_ACCEPTANCE.md` for the report revision. The measured installer was built from the verified working source before these harness and packaging changes were committed. Its embedded release revision is `4ad480d`.
- Physical Windows 11 x64 laptop, version 26H2, build 26300. Native Strawberry Perl 5.42.3 loaded the OpenSSL prerequisite modules. NASM 2.16.01, MSVC 14.51.36231, linker and nmake, and Windows SDK resource tools 10.0.26100.0 resolved. Build used Rust 1.99.1, Node 22.16.0, and Python 3.12 x64. Node 24 and PowerShell 7 remain the documented packaging environment.
- A clean locked npm install in scratch, Vite production build, native test build and optimized release build passed. The first offline Cargo build lacked locked `serde_json` 1.0.157. Fetching it resolved the failure. Fresh hash-pinned Python installation hit repeated PyPI wheel read timeouts. Source tests used the existing Windows development interpreter with the ONNX stack and installed Pango. Packaging used a copied private runtime and checked its versions against the current Windows lock.
- GUI tests used a build with the separate identifier `org.veilapp.windowsacceptance.4ad480d`. Verified the effective Roaming AppData directory through Tauri before opening fictional data. The existing Personal Vault and reference preview were left alone.

## Evidence

| Workflow | Result on this Windows laptop |
| --- | --- |
| Native desktop | WebView2 mounted the embedded frontend and navigated Settings and Anonymize. The Windows picker loaded a fictional French DOCX from a directory with spaces, accents, and a CJK character. Native close and restart preserved Default v1 and restored the exact fictional Vault record. Automated focus was intermittent in the subsequent review and save rehearsal. Physical shell drag-and-drop and application keyboard shortcuts remain untested. |
| Default v1 | Real native IPC used both pinned ONNX models and verified their artifacts. Horizon Small revision `a20835db9e671267b21a2951f5bf2c76e4901708` and Nym Small revision `4348999cd3c2e20c49615e9af7c6bbb45b64cd85` were imported from the read-only reference preview. Two offline Python engine scans per existing EN, FR, ES, AR fixture reproduced every expected scalar range. The 4,528-character English fixture found the final email twice. |
| Tracer | The network transfers stalled during this acceptance run. The supported setup could not resolve pinned Torch 2.8.0+cpu on its first attempt. The official index contained the exact Windows wheel and hash. Direct retrieval timed out during the 619 MB transfer. The model installer also reported an interrupted transfer. A cached file had the expected length but a different SHA-256 and was excluded. |
| TXT, CSV, DOCX, XLSX, PPTX and PDF | The automated Windows native IPC fixture passed for all six formats. It exercised reviewed pseudonymization, repeated occurrences, an approved occurrence and an untouched occurrence, unchanged source bytes, export and reopened Vault restoration. Physical CSV, Word, Excel and PowerPoint content was checked independently. This was one test of the desktop’s engine and writers. Full GUI interaction was not exercised for all six formats. |
| PDF | Fresh PDF rendering and re-import passed in the current runtime checks and the six-format fixture. The separate development test `test_local_bridge_returns_verified_pdf` passed for the original-layout backend. The verified base installer excludes that optional backend. |
| Vault and workers | The native app created and unlocked a disposable Vault, pseudonymized a record, restored the exact source, checked integrity, and locked. DPAPI key protection roundtrip, locked-destination preservation and retry, and Windows worker cleanup on cancellation and timeout passed. The targeted IPC fixtures confirmed a successful scan after cancellation and active profile persistence across worker restart. Live Windows Hello and closing the foreground app during an active scan remain untested. |
| Runtime probes and offline | The native executable ran `--check-runtime` and `--diagnostics` from the Unicode work directory. Both exited 0, reporting Windows x86_64 and successful engine, fictional detection, Vault history and TXT, CSV, DOCX and PDF checks. Offline inference used the engine’s offline controls. Physical network disconnection was outside this run. |
| Office | Real Windows loopback TLS passed device enrollment, approval and revocation, shared pseudonyms, publication and restoration with independent client sessions. No second physical device was available. Live Windows Hello reconnect and mixed-platform LAN remain outstanding. |

### Installer and portable

- The first NSIS staging attempt correctly rejected the reference runtime's `filelock` 4.2.4. Installed the hash-pinned 4.3.2 wheel into the staged copy and reran the Windows pin gate. Built the unsigned NSIS setup with `-BaseRuntimeOnly` and the WebView2 download bootstrapper option.
- The installer is `apps/desktop/src-tauri/target/windows-final-base-installer/Veil-Office-Setup.exe`, **139,171,238 bytes**. SHA-256 `7790167c5974bd82753099e8c7be5d406b0faad8bc766bdd86e3b5c51aea07f1`. The companion portable folder is **504,963,681 bytes** before model provisioning. No published assets.
- Extracted the exact NSIS archive with 7-Zip and ran `--check-runtime` and `--diagnostics` against the extracted payload. Both exited 0 outside the repository, with a system-only PATH and deliberately invalid developer Python and Pango paths. The companion portable runtime was also rehearsed from a Unicode temporary directory with the optimized release executable and both probes passed.
- The Full ZIP staging script was exercised separately. The native retry stalled at 9.32 MiB of the pinned standalone Python download and was stopped. No Full ZIP was produced or tested. The companion base portable folder above is a separate artifact. The setup wizard, upgrade and uninstall need a disposable Windows account.

### Detection comparison

The four short fixtures and long English fixture matched the earlier report’s ranges with Default v1 and only PERSON and EMAIL_ADDRESS selected. A separate fictional repeated-English sample, `Jean Martin met Jean Martin. Contact morgan@example.org twice: morgan@example.org.`, returned PERSON at 0–4 and 16–20, and EMAIL_ADDRESS at 37–55, 56–61, and 63–81. The extra email candidate was `twice`. This is useful comparison evidence alongside the profile, language, category, and pinned model information. The lecture and a matched Linux run were unavailable, so the team’s discrepancy remains unresolved. Detection thresholds and models were preserved.

### Confirmed fixes

- The Windows GUI harness waited for the removed Inference tab and old review and export controls. Updated it to follow the current Settings, reviewed-only action, comparison view, and export dialog. Its click helper now confirms the intended element is under the pointer after scrolling.
- The Windows file-dialog harness could not find legacy UI Automation controls in the actual document picker. Added a Unicode entry fallback restricted to Veil’s owned, foreground dialog. It fails explicitly if Windows will not grant focus.
- The Office installer now offers an explicit `-BaseRuntimeOnly` switch so optional Tracer availability does not block a Default v1 installer. The standard packaging path and Full ZIP requirements retain their existing behavior. The package report records the selected scope.

### Final manual rehearsal

On the demonstration account, install the base setup and import the two verified Default v1 bundles. With the app in the foreground, drag in the fictional lecture fixture, review one accepted and one rejected occurrence, save and reopen a fresh PDF through the Windows dialog, and repeat with the network disconnected. If Office is part of the demonstration, verify approval and reconnect with Windows Hello on two devices on the approved private network.
