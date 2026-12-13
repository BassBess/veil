# Veil Office progress

This file records the Office implementation and verification through Phase 13 on `feature/office-mode`.

- **Phase 1 — audit complete.** Started from a clean working tree. No repository or parent `AGENTS.md` was found. The architecture records the Personal Vault, Tauri, Python, import, export and model boundaries.
- **Phase 2 — modes.** Existing Personal navigation opens by default. The Office panel creates or starts a host, manages invitations, registers and signs in employees, and shows connectivity. A client can check or reconnect with its existing session and sign in again after a host restart. Returning to Personal ends the Office connection or stops the listener.
- **Phase 3 — service.** Embedded Rust TLS, explicit address and port selection, verified pairing, encrypted bootstrap, one-use invitations, and persisted accounts work over real loopback connections. The Office panel and backend use the same actions covered by the native state tests.

## Phases 4–5

- **Phase 4 — encrypted storage.** Host-owned SQLCipher tables now serve Office accounts, invitations, sessions and audit records. Starting a Phase 3 Office migrates its bootstrap while preserving the existing pairing identity. The schema and host-only content methods provide encrypted, digest-checked documents and revisions for the later sharing workflow. Backup metadata is present for the later backup phase. [Database](OFFICE_DATABASE.md)
- **Phase 5 — accounts and permissions.** The server supports role-aware invitations, employee administration, password changes, session expiry and revocation, bounded sign-in attempts, and one-use administrator recovery. Project authorization defaults to denied, including original identity access for Admins without an explicit grant. Administrative actions are accessible in the Office panel. [Security](OFFICE_SECURITY.md)

To exercise the new controls, start the Office with its existing administrator password. In **Office account**, generate and save a recovery code if needed. In **Employee invitations**, select the intended role by choosing **Invite member** or **Invite reviewer**. **Employees** loads the roster and exposes suspension, role updates and confirmed removals. For local recovery, stop hosting and use **Recover administrator password** on the original OS account.

## Run and verify

From `apps/desktop`, run `npm.cmd exec -- tauri dev`. Use the existing Python development setup for Personal analysis. The Office foundation runs entirely in Rust.

1. Open Veil. **Anonymize** is the default Personal page. Choose **Office** from the sidebar.
2. Choose **Set up an Office**. Enter a fictional Office name, administrator display name, username and a password of at least 12 characters. Use `127.0.0.1:7443` for local development. To reach another laptop, enter the host's assigned private IPv4 address and port, found under the active network adapter. Choose **Create and start hosting**.
3. On the host, copy the pairing code, verify it through a trusted channel, and create an employee invitation. On the other laptop, open **Office → Use invitation**. Enter the pairing code, invitation and individual account details. The host certificate fingerprint should match on both computers.
4. Stop and restart hosting. The employee should get a disconnected status on checking the connection, then be asked to sign in again after restart. The same account and pairing identity remain usable. If the host address changes, enter it in the address override. A registration whose reply is interrupted can be checked by signing in with the new account.

The automated tests use fictional data and temporary directories with two independent TLS clients on loopback. A physical two-computer LAN, native GUI interaction and installer creation remain manual or later-phase checks. Personal startup has no office listener. Local IPv4 binding supports loopback and private ranges. Discovery, IPv6 and a persistent client pairing library are outside this foundation.

## Windows verification

| Check | Result |
| --- | --- |
| Pre-change frontend suite | 34 passed |
| Pre-change Rust suite in sandbox | 89 passed, eight Windows Vault account-protection and file-replacement failures, 12 ignored |
| Pre-change Rust test binary with normal Windows permissions | 97 passed, zero failures, 12 ignored |
| Final frontend suite, lint and TypeScript production build | 34 passed. Lint and build passed. |
| Final Rust suite with normal Windows permissions | 101 passed, zero failures, 12 ignored |
| Targeted normally ignored Personal smoke tests | Three passed, covering verified neural models over native IPC, native PDF bridge output and repeated email review |
| New Rust module formatting | Passed |

The Office tests verified independent loopback clients, single-use invitations under concurrency, expired and revoked invitation rejection, invalid passwords, unauthenticated session rejection, logout, certificate mismatch rejection, port conflicts, encrypted reopen, persisted account access, restart behavior and Personal storage isolation. The native PDF dialog, Office WebView interaction and real LAN reachability were outside automated verification.

## Phases 4–5 verification

Windows Rust suite passed 105 tests with zero failures and 12 ignored. Eight Office tests exercised bootstrap migration, DPAPI-backed reopen, project isolation, content integrity, administrator recovery, role enforcement, session revocation, rate limiting, and repeatable TLS loopback. Frontend checks passed all 34 tests plus lint and production build. The first full Rust run caught a SQLCipher security-setting readback mismatch. The final run passed with explicit support for SQLCipher's text-valued enabled response. Native desktop interaction and physical LAN verification remain manual.

## Phase 6

The Office panel now includes authorized client, project and document lists, project assignments, search and refresh, uploads and downloads, revision history, and archive and recovery. The host checks document requests against stored project IDs and uses record versions and durable upload receipts. See the [Phase 6 walkthrough](OFFICE_PHASE6.md).

Windows verification passed 107 Rust tests with zero failures and 13 ignored. Independent clients over loopback TLS exercised project access, reviewer metadata filtering, upload retry, interrupted transfer, and concurrent edits. Four targeted ignored tests also passed, covering PDF and DOCX transfers through the Office host, Personal v1 inference over native IPC, Personal PDF export through the bridge, and repeated email review. All 34 frontend tests, lint, and the TypeScript production build passed. Physical LAN, desktop interaction, and native open and save dialogs remain manual checks.

## Phase 7

Office employees can analyze an authorized source with the existing local engine and publish a pseudonymized or anonymized TXT copy through the review panel. The host binds each review to the source revision and document version, allocates shared tokens inside the publish transaction, updates alias confirmations during corrections, and audits explicit restoration. Reviewers receive only authorized processed copies. [Phase 7 walkthrough](OFFICE_PHASE7.md)

Windows verification passed 108 Rust tests with zero failures and 14 ignored. One of those ignored tests passed separately, from a host-authorized Maya Chen snapshot through local Python detection, shared publication, and authorized restoration. The processed text contained `PERSON_001` and `EMAIL_001` and neither original value. Real loopback clients also verified project isolation, matching and correcting aliases, distinct identities with the same name, safe concurrency, retry, and restart. All 34 frontend tests, lint, TypeScript production build, and Office Rust formatting passed. The first sandboxed Rust run could not use account-key protection. The run with normal Windows account access passed. Native GUI clicks, file dialogs, and a physical LAN remain manual checks.

## Phase 8

Office Settings provides administrator-only overview and rename operations, actual database and document-storage sizes, recent employee activity, and paginated audit history. Employee, invitation, role, project assignment, password, network and administrator recovery controls remain available. The host never serves document contents or credentials through the management operations. Backup file operations and their audit events belong to Phase 9. [Office user guide](OFFICE_USER_GUIDE.md)

Windows Office suite passed 12 tests with zero failures and two ignored. The new real TLS test verifies management authorization, recent session removal, stale edits, rename persistence and audit redaction. An initial run exposed a SQLCipher page-size read issue in the overview. The verified code measures the database file directly. All 34 frontend tests, lint and the production build passed. Physical LAN and native desktop interaction remain manual.

## Phase 9

The host can create a passphrase-protected encrypted backup, verify it, and recover it into a newly staged folder. The desktop can host a recovered folder through a separate action. Recovery preserves the Office identity, independent storage and project history while invalidating old sessions, invitations and recovery codes. Backup files use a separately keyed SQLCipher snapshot and are published without overwriting an existing file. Backup jobs check available disk space, support cancellation, and write generic activity events. The connection panel retries temporary loss with bounded backoff while visible. Backup creation is manual. [Backup and recovery walkthrough](OFFICE_USER_GUIDE.md#back-up-and-recover-the-office)

Windows Office suite passed 13 tests with zero failures and two ignored. The backup test verified encryption, incorrect passphrase, corruption rejection, cancellation before writing, existing destination protection, a staged reopen with the original identity, and no changes to live access. Existing real loopback tests passed for interrupted transfer, retry and restart. All 34 frontend tests, lint and the production build passed. Native dialogs, physical LAN, and interactive reconnect timing remain manual.

## Phase 10

The connected Office now separates Documents, Team and Settings. The status header shows the Office, employee, role and connection. Certificate details and startup recovery expand on demand. Document navigation remains mounted while changing Office sections. The phase preserves Veil’s typography, palette, existing controls, and Personal navigation.

All 34 frontend tests, lint and the production build passed. Headless Chrome with a fictional desktop bridge verified section navigation, preserved client/project context, the 470 px viewport, and return to mode selection. Native WebView clicks and file dialogs remain manual. The real Office host and database paths are covered separately by the Phase 9 suite.

## Phase 11

Personal and Office review show detection readiness for the selected language, retain manual review, and give a direct path to guided setup for the two pinned Veil Default v1 models. Inference shows when no profile is active and lets users download, save or activate the recommendation explicitly. Windows release resolves the bundled interpreter and native PDF font libraries using the tracked installer and portable layouts. [Windows packaging](OFFICE_PACKAGING.md)

All 38 frontend tests, lint and production build passed. A headless Chrome smoke verified the empty-catalog guidance and both recommended download controls. A disposable catalog confirmed repeated model imports reused the two IDs. The native Windows resolver test, repeated-email review, and fictional PDF bridge test passed. Reopening the exported PDF found both replacement tokens and neither original value. The project venv lacked usable ONNX dependencies. The matching preview interpreter passed verified v1 model and PDF tests over native IPC with its pinned dependencies. No downloads or save dialogs were exercised in this phase.

## Phase 12

The Windows acceptance runner creates fictional PDF/DOCX fixtures and exercises the real TLS host with independent clients, SQLCipher, local detection, shared mappings and staged backups. The full Rust suite passed 111 tests with 14 ignored. The runner’s two ignored format and detection cases passed separately. All 38 frontend tests, lint, build and Office formatting passed. The full Python run reported eight errors from missing legacy French, Spanish and Arabic dependencies and the Windows mixed-Unicode PDF verification case. The report contains these limitations and a two-computer checklist. [Acceptance results](OFFICE_TEST_RESULTS.md) · [Demo](OFFICE_DEMO.md)

## Phase 13

Built the unified Windows x64 release and current-user NSIS setup. The installed desktop uses a private Python, ONNX, and Pango stack. The package uses the existing application data root for Office, the Personal Vault, and models. Its installer archive and extracted executable passed a native runtime probe. The source packaging script stages clean output with current Veil modules and generates the size and checksum report. During the release review, backup cancellation now handles errors while installing and clearing the SQLite progress callback. The isolated recovery test passed after that fix. [Windows packaging and measurements](OFFICE_PACKAGING.md)

## Main integration and setup polish

Office setup defaults to this computer and offers explicit LAN hosting with local IPv4 choices, manual entry, and a collapsible port setting. Existing accounts keep their current passwords. New Office credentials require 12 ASCII letters and digits, including at least one of each. The host can open Team directly to invite employees. Settings includes a Help tab, and the Office settings and setup screens include an Office guide.

The main merge retains the semantic detection and Windows full-package work already on main. The Windows runtime resolver supports the full portable package and the Office installer and portable layouts. Office analysis continues using its existing plain-text snapshot path. The Personal document flow retains table metadata for structured detection.

Frontend lint, the production build and all 38 frontend tests passed. A browser smoke test with a fictional desktop bridge covered hosting choices, password validation, Help, the mode indicator, both project rename flows, Vault opening and closing animations, download progress and cancellation controls, and Inference navigation. The Windows Office acceptance runner passed 14 regular tests plus both real TLS and local engine checks that require fictional PDF and DOCX fixtures. The targeted Python Phase 7 suites passed 17 tests with four skipped. The staged Windows x64 release passed its native runtime probe for the local engine, PDF and DOCX round trips, Office TLS and encrypted storage.

The full Windows Rust rerun passed 114 tests with 15 ignored. In the first parallel run, one Vault deletion test reported a file replacement error. It passed when run on its own and again in the full rerun with two test threads.

## Resume

Use the [two-computer checklist](OFFICE_TEST_RESULTS.md#two-computer-checklist) to verify the setup wizard, Windows file dialogs and physical LAN. For an installed upgrade test, start from a disposable copy of existing Office and Personal data and verify that all data still opens. The optional legacy language assets and the Windows mixed-Unicode PDF verification case are recorded in the acceptance report.
