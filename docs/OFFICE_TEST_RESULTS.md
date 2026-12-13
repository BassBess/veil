# Veil Office acceptance on Windows

## Executed checks

| Check | Result |
| --- | --- |
| `cargo test --locked --lib` with normal Windows account access | 111 passed, 0 failed, 14 ignored |
| `scripts/test-office-windows.ps1` with the local Python runtime and Pango DLL directory | 13 Office tests passed. The separate PDF/DOCX and live local engine tests both passed. |
| Native Windows profile and export tests with a disposable catalog | Both pinned v1 models ran through IPC. The reopened fictional PDF contained `PERSON_001` and `EMAIL_001` and neither original value. Repeated-email selection also passed with the development interpreter. |
| `npm.cmd run lint`, `npm.cmd run build`, and Node frontend tests | Lint and TypeScript/Vite build passed. All 38 tests passed. |
| Rust formatting | Office modules passed. Repository-wide formatting reports pre-existing differences in files such as `database/bootstrap.rs` and `database/connection.rs`. |
| Python unittest discovery with the Windows development environment | 226 tests ran, with 16 skips and 8 reported errors. Seven errors were legacy-language cases missing French, Spanish or Arabic development assets. The remaining mixed Unicode PDF case failed its output-verification check. |
| Headless Chrome with a fictional desktop bridge | Office navigation retained project context. Narrow layout and Lite readiness passed. |
| Windows x64 release and NSIS archive | Build and extraction passed. The executable extracted from the installer passed its private Python, PDF/DOCX round trip, encrypted Office storage and loopback TLS probe. The setup wizard was not run. |

In the mixed Unicode PDF fixture, the Windows font stack omitted an emoji joiner in extracted PDF text. Veil rejected the changed output. TXT and DOCX remain available for that fixture. The exact sample and checks are in `test_pdf_renders_unicode_wraps_and_fails_for_missing_glyph`.

## Real host acceptance

The runner creates a temporary Office and fictional fixtures. It uses a Rust TLS listener bound to loopback plus independent authenticated client sessions, with no external cloud service or physical LAN. Run in a Windows user session with access to DPAPI. Provision the development interpreter and Pango first. [Windows PDF dependencies](document-import.md#pdf-export-on-windows)

```powershell
.\scripts\test-office-windows.ps1 -NativeDllDirectory C:\msys64\ucrt64\bin
```

| Acceptance items | Evidence |
| --- | --- |
| 1–6 and 30 | Personal starts independently, retains local data, opens no listener, and stays separate across Office create, stop, mode switch and second-client connection. Existing Personal Vault tests ran with the Windows account credential path. |
| 7–11 and 24 | Real TLS verifies invitation use and expiry, login, rejection of invalid credentials, unauthenticated access, and revoked sessions. |
| 12–17 | Independent Office clients exercise project creation and assignment, unassigned access refusal, fictional transfer, and reviewer access boundaries. |
| 18–23 | Local Python detection supplies a host-authorized fictional review. TLS tests cover shared token reuse, alias correction, same-name separation, atomic concurrent allocation, project isolation, and explicit restoration. |
| 25–29 | Tests reject stale or interrupted writes, check restart and pinned host identity, and open a restored encrypted backup while the live Office remains separate. |
| 31–32 | Office PDF/DOCX and TXT transfers, Personal PDF bridge checks, repeated occurrence review, and v1 model detection ran through the native paths. |

## Two-computer checklist

1. Start Personal on the second laptop. Open its existing Vault or use a temporary Personal profile and confirm it works before connecting to any Office.
2. On the host, explicitly choose its private IPv4 address and port. Give the second laptop the pairing code through a trusted channel. Join with a new invitation, then verify expired and reused invitations fail.
3. Use fictional PDF, DOCX, and TXT files. Test Windows open and save dialogs, project access, revision conflicts, disconnect and reconnect. Open a Reviewer session and verify it only sees permitted processed content.
4. Confirm the same identity in two source documents and reuse its token. Publish, test restoration with and without an explicit grant, and confirm the administrator can see activity.
5. Create a backup to a new file, verify it, and prepare a separate recovery folder. Stop onboarding and serving from the original Office before testing the recovered host.

Physical LAN, native save/open dialogs, and live installer interaction remain manual.
