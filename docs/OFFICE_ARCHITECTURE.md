# Veil Office architecture

## Existing application

React keeps Personal navigation, document input, review state and engine readiness in the desktop WebView. Tauri commands in `apps/desktop/src-tauri/src/lib.rs` enter Rust for document file authorization, review validation, replacement, Vault operations and native dialogs. The existing Python worker communicates over local pipes and handles parsing, detection, model catalogs, profiles and rendering. Office does not require a browser network permission or a new Python worker.

Personal data is stored through the Vault's encrypted SQLCipher infrastructure. Vault bootstrap and operating-system account protection are distinct from the occurrence ledger and the per-project mappings used for restoration. Personal preview authorization binds the project, document and reviewed ranges before output. Office must have a separate data root and eventually its own server-side authorization and persistence. [Personal foundation contract](phase6-foundation-contract.md) · [Vault architecture](database/ARCHITECTURE.md)

TXT, PDF and DOCX import and export retain the existing Rust authorization and Python parsing boundaries. Model readiness, optional downloads and profile activation remain local. Tauri's existing packaging configuration and release runtime lookup continue to govern this work. [Document import](document-import.md) · [Packaging and recovery](phase6-packaging-and-recovery.md)

## Phase 1–3 boundary

```text
React Personal views    → existing Tauri commands → Personal Vault and Python
React Office panel      → Office Tauri commands   → Rust TLS client
                                                     │
                                                 local network
                                                     │
explicit host controls → Rust TLS listener         → encrypted Office bootstrap
```

The Office bootstrap contains a format version, TLS identity and the minimum account and invitation records needed to exercise real pairing and onboarding. The host opens it with its administrator password. It is stored independently under the application data directory. There is no Office document store, SQL schema, permission matrix or Personal migration in Phases 1–3.

Each desktop starts in Personal mode. The host must explicitly bind a specific private IPv4 or loopback address and port. A pairing code carries the endpoint and per-Office certificate through a channel the employee already trusts. The Rust client validates the TLS certificate before transmitting any credentials. An expiring single-use invitation authorizes registration. Each authenticated connection exchanges one bounded JSON request and response.

## Storage and protocol

- The bootstrap is `office-host/bootstrap.v1` under Tauri app data. Its version marker and salt are authenticated alongside the ciphertext. Argon2id derives a 256-bit AES-GCM key from the administrator password and a random salt. Saves use a fresh random nonce and a synced same-directory temporary file before atomic publication. A file lock allows one local host to own the bootstrap at a time.
- Argon2id password hashes have independent salts. The bootstrap keeps invitation token hashes, expiry times and public management IDs. Registration publishes the new account and consumes the invitation together. Session tokens stay in native process memory, expire after eight hours and end on logout or host restart. The bootstrap password is required at each host start.
- TLS 1.3 uses Rustls with Ring and the `veil-office/1` application protocol identifier. The supplied certificate is the only trust anchor. The verifier checks its name and validity, and the client compares the peer's leaf certificate byte for byte before it sends the first request. Pairing requires an already trusted channel for the initial code. [Rustls configuration](https://docs.rs/rustls/0.23.49/rustls/struct.ConfigBuilder.html)
- Each connection has a six-second I/O budget and an 8 KiB frame limit. The listener bounds parallel connections, and sign-in attempts have a host-wide rate limit. Stop closes the listener and active sockets and joins the workers. Personal mode remains available independently. LAN firewall policy and process permissions stay under the user's control.

## Phases 4–5

New and migrated Windows Offices use a host-owned SQLCipher database with a DPAPI-protected key. The migration keeps the Office certificate, accounts and unused invitations. Employee account administration and explicit project permissions run in the authenticated Rust service. The Personal storage and Python paths remain separate. [Database and migration](OFFICE_DATABASE.md) · [Authentication and authorization](OFFICE_SECURITY.md)

## Phases 6–7

```text
Office desktop  ← authorized extracted text ─  TLS host and encrypted Office database
     ↓                                                    ↑
local Python engine → occurrence review ─ confirmed replacements and source version
```

The host creates the published copy from its stored source, allocates scoped tokens atomically, and serves processed text or authorized restoration on demand. The employee desktop runs the existing Python engine using its own active profile. [Document sharing](OFFICE_PHASE6.md) · [Shared pseudonymization](OFFICE_PHASE7.md)
