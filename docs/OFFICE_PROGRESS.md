# Veil Office progress

Work is limited to Phases 1–3 on `feature/office-mode` from `54c16cb`. No Phase 4 schema or document storage is in scope.

- **Phase 1 — audit complete.** Started from a clean working tree. No repository or parent `AGENTS.md` was found. The architecture records the Personal Vault, Tauri, Python, import, export and model boundaries.
- **Phase 2 — modes.** Existing Personal navigation opens by default. The Office panel creates or starts a host, manages invitations, registers and signs in employees, and shows connectivity. A client can check or reconnect with its existing session and sign in again after a host restart. Returning to Personal ends the Office connection or stops the listener.
- **Phase 3 — service.** Embedded Rust TLS, explicit address and port selection, verified pairing, encrypted bootstrap, one-use invitations, and persisted accounts work over real loopback connections. The Office panel and backend use the same actions covered by the native state tests.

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

## Resume

Stay on `feature/office-mode`. Wait for explicit authorization before starting Phase 4. Begin that phase with the encrypted Office relational schema and migrations behind `apps/desktop/src-tauri/src/office/store.rs`. Retain the bootstrap identity across migration, use disposable copies in tests, and preserve the current Personal store. Document sharing, project access, enrollment administration, backups, and packaged builds remain later phases. Keep the repeatable TLS checks with `cargo test --locked --lib office::tests` from `apps/desktop/src-tauri`.
