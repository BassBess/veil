# Office database

The host opens `office-host/storage.v1/office.db` under Tauri app data. The Personal Vault uses its existing store. `protected-key` contains a Windows DPAPI-wrapped random key or a macOS Keychain reference. The host exclusively locks `office-host/host.lock` while opening, migrating or serving the database. The key and database never travel through LAN requests. [SQLCipher API](https://www.zetetic.net/sqlcipher/sqlcipher-api/) · [Windows DPAPI](https://learn.microsoft.com/en-us/windows/win32/api/dpapi/nf-dpapi-cryptprotectdata)

```mermaid
erDiagram
    OFFICE ||--o{ CLIENT : owns
    CLIENT ||--o{ PROJECT : groups
    PROJECT ||--o{ PROJECT_MEMBERSHIP : assigns
    USER ||--o{ PROJECT_MEMBERSHIP : joins
    PROJECT_MEMBERSHIP ||--o{ PROJECT_PERMISSION : grants
    ROLE ||--o{ USER : classifies
    USER ||--o{ SESSION : signs_in
    PROJECT ||--o{ DOCUMENT : contains
    DOCUMENT ||--o{ DOCUMENT_REVISION : versions
    DOCUMENT_REVISION ||--o{ DOCUMENT_CONTENT : contains
    PROJECT ||--o{ IDENTITY : scopes
    IDENTITY ||--o| PSEUDONYM_MAPPING : maps
```

The schema also stores invitations, identity aliases, bounded audit events, Office settings and backup metadata. The latter two are persistence foundations for later application features. See [the checked-in schema](../apps/desktop/src-tauri/src/office/schema.sql).

Document content keys include document ID, revision and content kind. Original bytes, extracted text, processed text and restoration records occupy separate records. SQLCipher encrypts their pages. Bounded host-only methods verify each content digest before returning data and resolve authorization from the document’s stored project ID. Office schema version 5 stores projects directly with Office-wide unique names. On upgrade from versions 1–4, the host preserves project IDs, assigns numeric suffixes to duplicate names and carries archive status onto each project. It checks references before committing the transaction. [Shared document workflow](OFFICE_PHASE6.md)

Schema version 3 adds project-scoped counters, a lookup index for confirmed aliases, the source revisions that confirmed each alias, and idempotent publication receipts. The host allocates tokens, applies reviewed replacements and commits the processed text, reversible occurrence record, alias confirmations and audit event in one transaction. The restoration record points to individual replacement positions in the processed text. The same token spelling may appear in different projects, and several identities may share an alias within a project. [Shared pseudonymization](OFFICE_PHASE7.md)

Backup metadata records the time, creating administrator and snapshot digest. Archive files are encrypted separately from the live database. A recovery folder contains its own `storage.v1` tree and OS-protected key. [Backup and recovery](OFFICE_USER_GUIDE.md#back-up-and-recover-the-office)

## Bootstrap migration

Starting a Phase 3 Office verifies its original password, reads the authenticated bootstrap and provisions the current schema in a sibling staging directory. One transaction carries across the Office name, administrator, employee password hashes, live invitations and TLS identity. Existing employees become Members. SQLite closes before the host publishes the directory containing both the database and protected key. After the host reopens and authenticates the new database, it removes the old bootstrap containing the previous TLS private key. An unreadable published database fails closed. Schema upgrades check the application ID and apply all pending migrations in one transaction.
