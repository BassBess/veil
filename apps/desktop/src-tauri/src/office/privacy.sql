CREATE TABLE pseudonym_counters (
    project_id TEXT NOT NULL REFERENCES projects(id),
    prefix TEXT NOT NULL,
    last_number INTEGER NOT NULL CHECK (last_number > 0),
    PRIMARY KEY (project_id, prefix)
);
CREATE INDEX identity_alias_lookup ON identity_aliases(project_id, alias, identity_id);
CREATE TABLE privacy_alias_sources (
    project_id TEXT NOT NULL,
    identity_id TEXT NOT NULL,
    alias TEXT NOT NULL,
    document_id TEXT NOT NULL,
    revision INTEGER NOT NULL,
    PRIMARY KEY (project_id, identity_id, alias, document_id, revision),
    FOREIGN KEY(project_id, identity_id, alias)
        REFERENCES identity_aliases(project_id, identity_id, alias) ON DELETE CASCADE,
    FOREIGN KEY(document_id, revision)
        REFERENCES document_revisions(document_id, revision) ON DELETE CASCADE
);
CREATE INDEX privacy_alias_sources_document ON privacy_alias_sources(document_id, revision);
CREATE TABLE privacy_receipts (
    actor TEXT NOT NULL REFERENCES users(username),
    request_id TEXT NOT NULL,
    request_hash BLOB NOT NULL CHECK (length(request_hash) = 32),
    document_id TEXT NOT NULL,
    revision INTEGER NOT NULL,
    PRIMARY KEY (actor, request_id),
    FOREIGN KEY(document_id, revision) REFERENCES document_revisions(document_id, revision)
);
