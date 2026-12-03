# Vault relational model

```mermaid
erDiagram
    PROJECTS ||--o{ PSEUDONYM_MAPPINGS : scopes
    PROJECTS ||--o{ PROCESSING_HISTORY : scopes
    PROJECTS ||--o{ DETECTION_RULES : scopes
    PROCESSING_HISTORY ||--o{ REPLACEMENT_OCCURRENCES : records
    PII_CATEGORIES ||--o{ REPLACEMENT_OCCURRENCES : classifies
    PII_CATEGORIES ||--o{ PSEUDONYM_MAPPINGS : classifies
    PII_CATEGORIES ||--o{ DETECTION_RULES : classifies
    PII_CATEGORIES ||--o| PSEUDONYM_COUNTERS : reserves
    PROJECTS {
        TEXT project_id PK
        TEXT name
        TEXT name_key UK
        INTEGER position UK
    }
    PII_CATEGORIES {
        TEXT code PK
        TEXT token_prefix UK
    }
    PSEUDONYM_MAPPINGS {
        TEXT mapping_id PK
        TEXT project_id FK "part of two scoped unique keys"
        TEXT category_code FK "unique with project_id and normalized_value"
        TEXT original_value
        TEXT normalized_value "unique with project_id and category_code"
        TEXT pseudonym UK "Vault-wide"
        INTEGER position "unique with project_id"
    }
    REPLACEMENT_OCCURRENCES {
        TEXT record_id PK,FK
        INTEGER ordinal PK
        TEXT original_value
        INTEGER source_start
        INTEGER source_end
        INTEGER output_start
        INTEGER output_end
        TEXT category_code FK
        TEXT token
        TEXT historical_mapping_id "snapshot, nullable"
        INTEGER group_ordinal "same-record reference, nullable"
    }
    PROCESSING_HISTORY {
        TEXT record_id PK
        TEXT project_id FK "unique with position"
        TEXT mode
        TEXT processed_text
        TEXT original_text "nullable"
        INTEGER replacement_count
        INTEGER position "unique with project_id"
        INTEGER ledger_complete
    }
    DETECTION_RULES {
        TEXT project_id PK,FK "composite PK with position"
        INTEGER position PK "composite PK with project_id"
        TEXT phrase
        TEXT category_code FK
    }
    PSEUDONYM_COUNTERS {
        TEXT category_code PK,FK
        INTEGER high_water
    }
```

Project foreign keys cascade on deletion. Occurrences belong to one encrypted history record and can reference a representative occurrence in that record. Historical mapping identifiers are snapshots. Mapping deletion leaves them available for history. [Schema](SCHEMA.md)
