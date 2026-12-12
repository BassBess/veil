ALTER TABLE clients ADD COLUMN version INTEGER NOT NULL DEFAULT 1 CHECK (version > 0);
ALTER TABLE documents ADD COLUMN version INTEGER NOT NULL DEFAULT 1 CHECK (version > 0);
CREATE TABLE upload_receipts (
    actor TEXT NOT NULL REFERENCES users(username),
    transfer TEXT NOT NULL,
    request_hash BLOB NOT NULL CHECK (length(request_hash) = 32),
    document_id TEXT NOT NULL,
    revision INTEGER NOT NULL,
    PRIMARY KEY(actor, transfer),
    FOREIGN KEY(document_id, revision) REFERENCES document_revisions(document_id, revision)
);
