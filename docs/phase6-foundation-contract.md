# Veil foundation contract

Desktop review/export and persistent Python IPC are version 1. The app-data identifier remains `com.tauri.dev`. Vault bootstrap and SQLCipher schema remain version 1 and 2 respectively. The model catalog advances to schema 4. Profile and adapter formats, model and profile IDs, category codes, and the Veil Default v1 recipe retain their existing meanings.

## Ownership and trust boundaries

| Owner | Responsibilities |
| --- | --- |
| React | Local presentation, review decisions, grapheme-aware manual selection, partial-output confirmation, and scope/readiness messages. Web storage holds category and import-limit preferences. |
| Rust and Tauri | Native file authorization, scalar validation, replacement, identity links, preview revisions, export authorization and publication, subprocess supervision, and encrypted Vault operations. |
| Python | Local model and rule inference, model catalog, document extraction and text-derived rendering. |
| Download process | Explicit public model fetch and verification. Receives model IDs, authorization, and cancellation data. |
| SQLCipher Vault | Project rules and identity mappings, protected history, and exact canonical originals. |
| SQLite model catalog | Artifact hashes, source receipts, local label approvals, profiles, and active profile. |

Manual source, review, imported Word snapshots and anonymous output are in session memory. Anonymous processing has no Vault or model requirement. Document bytes and render intermediates travel through local pipes. The atomic save uses a temporary processed file in the destination directory. Logs and errors omit source text, credentials, and personal paths. Protection at rest covers encrypted Vault files. The unlocked process, OS memory and swap, clipboard, explicit exports, compromised hosts and forensic recovery are outside that boundary.

## Review and export

- Source means the exact pasted string received by Rust or imported text after UTF-8 decoding and CRLF/CR-to-LF normalization. Restoration returns the stored canonical string. File bytes, container properties and layout are outside restoration.
- Requests use UTF-8 JSON. Size limits count bytes. Reviewed offsets are zero-based Unicode scalar positions with an exclusive end. Rust validates exact source spelling, bounds, IDs, category codes and overlap before mapping. Rust sorts input into document order for compatibility. Adjacent spans are valid. The source limit is 500,000 bytes. A review can submit 20,000 spans, 128 bytes per ID and 4,000,000 aggregate bytes in IDs, values and categories. These limits apply after Tauri receives JSON. React converts UTF-16 textarea indices and rejects partial manual grapheme selections. Neural spans keep their original scalar boundaries. [Unicode UAX #29](https://www.unicode.org/reports/tr29/)
- The canonical taxonomy lives in `engines/python/veil_engine/entities.json`. Rust accepts listed exact aliases and existing `CUSTOM_` codes, which allow up to 32 uppercase ASCII letters, digits and underscores after the prefix. A leading letter and nonempty segments are required. Mapping key normalization leaves source bytes untouched. Existing persistent numeric keys are preserved. Temporary phone/card mappings canonicalize supported numeric display variants.
- A preview revision binds source text, project, mode and approved spans in React. The native UI submits a revision and Rust verifies it before computing output. Omitted revisions remain accepted for previous private IPC callers that supply a complete source and spans. Identity link confirmations additionally bind the source, project, categories, member IDs and offsets. Source edits, review changes, project switches, import, cancellation and lock invalidate preview authorization. Authorized previews or unlocked history are rechecked immediately before saving.
- Document-local tokens can repeat for the same identity. Confirmed separation reserves distinct tokens. Persistent mappings are project-scoped with Vault-wide counters. New tokens skip literal source collisions. A previously saved token appearing literally in the source causes an error and rolls back the mapping transaction. Confirmed links stay document-local. Exact restoration uses history. Standalone mapping lookup cannot recover unsaved separation tokens, document-local tokens, or deleted mappings.
- Quick processing reports accepted, unresolved, rejected and skipped rows and requires confirmation for partial and zero-selection output. Individual-review-required and correction-needed rows remain unresolved. An unlocked project can make a zero-selection pseudonymization preview without creating history. Verification reconstructs output from reviewed replacements. Known-value checks report bounded exact matches in unchanged text, token collisions, and advisory case/whitespace matches. A clean check provides no estimate of detection completeness. Context and unreviewed values can still identify people in either protection mode.

## Document scope

| Format | Supported scope |
| --- | --- |
| TXT | UTF-8 with optional BOM and normalized line breaks at import. Export writes the exact processed UTF-8 preview. |
| CSV | String cells flattened with a pipe separator. Includes headers and leading zeros. Fields and quoting are bounded. |
| XLSX | Flattened cached values by sheet. Hidden cells and sheets can contribute values. Formulas are never evaluated. Layout, links, comments and objects are outside extraction. |
| PDF | Extractable page text with page and stream limits. Image-bearing and sparse pages produce warnings. Forms, annotations and attachments are outside reviewed text. Fresh export is checked by extracting its text. Verification elides layout whitespace and directional controls, and checks character counts for bidirectional text because readers can reorder runs. |
| DOCX | Existing body, table, header and footer extraction. Unsupported or hidden content produces warnings. Text-derived DOCX creates three fresh OOXML parts and reopens them for exact text verification. Formatting-preserving DOCX retains original package parts, reports supported known-value matches and requires explicit acknowledgement. |

Imports allow regular files up to 100 MiB, subject to the chosen limit. Expansion, entries, per-file archive limits and XML complexity are separate. Unsafe names, duplicate canonical names, encryption, macros, nested ZIP headers and DTDs in inspected XML are rejected. PDF import allows 500 pages. OCR and complete container sanitization are outside the extraction contract.

## Worker and asset lifecycle

- Developer builds use the designated Python environment. Release resolves the Python interpreter relative to installed resources and uses isolated imports. One local persistent service handles line-delimited JSON with a version handshake and echoed request IDs. Errors include a content-free message and an error code where supplied. Incomplete runs are errors. The download worker has progress frames. The one-shot bridge handles parsing and export, with a bounded JSON header plus exact input bytes for imports.
- Persistent request/response limits are 5 MB and 16 MB. Handshake and total budgets are 20 and 180 seconds. Both writing and reading share a deadline. Cancel is independent of the inference lock. A broken worker is torn down, and the next request starts a fresh worker. The document worker has a 90-second deadline. On Linux it has a 1.5 GiB address-space limit and an 85 CPU-second limit. Inference also uses existing resource budgets. Containment remains limited as described in the hardening report.
- Adapters declare schema, ID, architecture, capability, language coverage, categories/mappings, file sizes, digests and interface requirements. Existing ONNX span and classifier adapters use supported CPU graphs and JSON tokenizers. GLiNER uses the pinned local boundary format and compatible optional dependencies. Legacy Presidio, spaCy and Stanza paths remain. Digest verification establishes artifact identity. Valid model files can still consume excessive resources.
- Installations stage and hash assets before publication. A complete same-digest orphan can register on retry. Unexpected paths are preserved for review. Local label approval reuse draws from installed contributors. Removal cascades to its approvals. Saved adapter mappings and inactive profiles remain. Switching profiles is explicit. No automatic neural fallback or model download occurs during inference.

## Vault

SQLCipher 4 opens a generation bound to an authenticated bootstrap. AES-GCM wrapping, Argon2id parameters, native-account options, existing relational constraints and legacy recovery copies remain. Routine open authenticates and checks schema invariants. **Verify Vault integrity** checks SQLite integrity, foreign keys and SQLCipher page authentication while unlocked. Lock closes the connection and drops the key. Use the quiescent backup and isolated recovery procedure. [SQLCipher API](https://www.zetetic.net/sqlcipher/sqlcipher-api/) · [SQLite atomic commit](https://sqlite.org/atomiccommit.html)
