# SQLCipher schema version 3

A fresh keyed connection applies the [initial schema](../../apps/desktop/src-tauri/src/database/migrations/001_initial.sql), taxonomy additions and [occurrence migration](../../apps/desktop/src-tauri/src/database/migrations/002_occurrence_ledger.sql) in one immediate transaction. It writes `application_id=0x5645494c` and `user_version=3` there. Opening schema 1 applies the taxonomy additions and then the occurrence migration. Opening schema 2 adds the occurrence ledger. Both retain historical rows, counters and tokens. The new schema is checked before committing a migration. Opening requires the application ID, a supported version, the known tables and the General row. The SQL schema version is independent of the bootstrap and cipher compatibility formats.

Nullable columns are marked in the table. Uniqueness is case-sensitive on stored SQL strings. Rust computes the normalized keys for comparison.

| Table | Column | SQLite type and constraint |
| --- | --- | --- |
| projects | project_id | TEXT PK. General uses `default`. Named projects use UUIDs. |
| | name | TEXT. Rust enforces 1–80 Unicode scalar characters after trimming and SQL enforces 1–320 UTF-8 bytes. |
| | name_key | TEXT unique and nonempty. Lowercase display name per Rust normalization. General case-insensitive name reserved. |
| | position | INTEGER unique and nonnegative. General has position zero. Named projects have positive positions. |
| pii_categories | code | TEXT PK. Entries seeded by the versioned SQL migration. |
| | token_prefix | TEXT unique. |
| pseudonym_mappings | mapping_id | TEXT PK, UUID. |
| | project_id | TEXT FK → projects, ON DELETE CASCADE. |
| | category_code | TEXT FK → pii_categories. |
| | original_value | TEXT, 1–10,000 UTF-8 bytes. First trimmed representation retained. |
| | normalized_value | TEXT nonempty. A derived index key, never exposed for independent editing. |
| | pseudonym | TEXT globally unique. |
| | position | INTEGER nonnegative. Unique with project_id. |
| processing_history | record_id | TEXT PK, UUID. |
| | project_id | TEXT FK → projects, ON DELETE CASCADE. |
| | mode | TEXT restricted to `pseudonymize` or historical `anonymize`. |
| | processed_text | TEXT, exact historical output. |
| | original_text | Nullable TEXT. Non-null is limited to pseudonymize and at most 500,000 UTF-8 bytes. |
| | replacement_count | INTEGER, 1–500,000. Counts approved spans. |
| | position | INTEGER nonnegative, unique with project_id. Lists return descending positions. |
| | ledger_complete | INTEGER 0 or 1. Complete is restricted to restorable pseudonymized records with at most 20,000 occurrences. Old history defaults to unavailable. |
| replacement_occurrences | record_id, ordinal | Composite PK. History FK cascades on deletion. Ordinal is zero-based and less than 20,000. |
| | original_value | Exact source spelling. |
| | source_start, source_end | Half-open Unicode scalar range in `original_text`. |
| | output_start, output_end | Half-open Unicode scalar range in `processed_text`. |
| | category_code, token | Actual approved category (including custom categories) and rendered token. A linked alias's category can differ from the representative's category. |
| | historical_mapping_id | Nullable immutable identifier of the mapping used when saved. The live mapping can be deleted independently. Explicit separation leaves this field empty. |
| | group_ordinal | Nullable representative ordinal in the same record, set for explicitly confirmed linked groups. The composite self-reference is deferred. A separate index supports reference checks. |
| detection_rules | project_id | TEXT FK → projects, ON DELETE CASCADE. Part of composite PK. |
| | position | INTEGER 0–199. Part of composite PK. |
| | phrase | TEXT 1–500 UTF-8 bytes. Rust rejects whitespace-only phrases. |
| | category_code | TEXT FK → pii_categories. |
| pseudonym_counters | category_code | TEXT PK and FK → pii_categories. |
| | high_water | INTEGER nonnegative. Preserves assigned and skipped numbers even after deletes. |

Triggers protect General and cap the Vault at 100 named projects and 100 history rows per project. Every connection enables foreign keys. Unique keys and PKs provide indexes for scoped positions, category/value lookup, record IDs and token uniqueness. The catalog and Rust, TypeScript and Python category contracts are compared by a regression test.

One transaction saves mappings, counters, canonical source, rendered output, and all occurrences. Rust validates the full source and output against the ledger. History list operations omit originals and occurrences. The details endpoint returns at most 25 occurrences at a time and checks live mapping status within the record's project. Selective preview resolves ordinals on the backend using both saved texts. History deletion and project deletion cascade to occurrences. Deleting a mapping keeps that occurrence's historical identifier, token and spelling.

`(project_id, category_code, normalized_value)` is unique. PERSON, LOCATION and ORGANIZATION fold Unicode whitespace to single spaces and use Rust lowercase. Other categories trim outer whitespace and keep internal whitespace/case. Unicode canonical normalization and email-specific rules would change existing behavior. Global counter increment is checked. A fresh candidate is skipped if its exact token occurs in source text. A previously saved token appearing literally in the source is a reviewed-processing error and rolls back the transaction.

### Synthetic examples

- Project `default`, name `General`, key `general`, position 0.
- Category `PERSON`, prefix `PERSON`. A PERSON counter of 7 holds even if mapping 7 has been deleted.
- Mapping with UUID, project `default`, category `PERSON`, original `Avery  Quill`, normalized `avery quill`, token `PERSON_007`, position 0.
- Pseudonymized history with UUID, project `default`, output `Welcome PERSON_007`, original `Welcome Avery  Quill`, count 1, position 0.
- Rule `(default, 0, "internal project phrase", INDIRECT_IDENTIFIER)`. An identical rule at position 1 is allowed.

Explicit positions preserve relative ordering. After deletion the next position grows from the last remaining one. Position values have no external meaning and can be reused at the end. Token suffixes have separate high-water state and are not recycled by these operations.

The legacy serialized-envelope size limit remains a guard on import. SQLCipher has no whole-Vault JSON envelope limit. Existing per-project, history, phrase, span and mapping bounds still apply, with storage additionally bounded by local disk.
