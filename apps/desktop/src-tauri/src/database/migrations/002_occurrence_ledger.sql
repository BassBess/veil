ALTER TABLE processing_history ADD COLUMN ledger_complete INTEGER NOT NULL DEFAULT 0
    CHECK (ledger_complete = 0 OR (ledger_complete = 1 AND mode = 'pseudonymize'
        AND original_text IS NOT NULL AND replacement_count <= 20000));

CREATE TABLE replacement_occurrences (
    record_id TEXT NOT NULL REFERENCES processing_history(record_id) ON DELETE CASCADE,
    ordinal INTEGER NOT NULL CHECK (ordinal >= 0 AND ordinal < 20000),
    original_value TEXT NOT NULL CHECK (length(CAST(original_value AS BLOB)) BETWEEN 1 AND 500000),
    source_start INTEGER NOT NULL CHECK (source_start >= 0),
    source_end INTEGER NOT NULL CHECK (source_end > source_start AND source_end <= 500000),
    output_start INTEGER NOT NULL CHECK (output_start >= 0),
    output_end INTEGER NOT NULL CHECK (output_end > output_start),
    category_code TEXT NOT NULL REFERENCES pii_categories(code),
    token TEXT NOT NULL CHECK (length(token) BETWEEN 1 AND 64),
    historical_mapping_id TEXT,
    group_ordinal INTEGER,
    PRIMARY KEY (record_id, ordinal),
    FOREIGN KEY (record_id, group_ordinal) REFERENCES replacement_occurrences(record_id, ordinal)
        DEFERRABLE INITIALLY DEFERRED,
    CHECK (group_ordinal IS NULL OR historical_mapping_id IS NOT NULL)
) STRICT, WITHOUT ROWID;

-- WITHOUT ROWID indexes append the record key. The foreign-key cascade uses
-- group_ordinal and record_id together to find referencing occurrences.
CREATE INDEX replacement_occurrences_group ON replacement_occurrences(group_ordinal);
