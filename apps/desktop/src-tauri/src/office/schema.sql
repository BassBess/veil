CREATE TABLE offices (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    name TEXT NOT NULL,
    host_user TEXT NOT NULL REFERENCES users(username) DEFERRABLE INITIALLY DEFERRED,
    certificate BLOB NOT NULL,
    private_key BLOB NOT NULL,
    recovery_hash TEXT
);
CREATE TABLE roles (id TEXT PRIMARY KEY);
INSERT INTO roles VALUES ('admin'), ('member'), ('reviewer');
CREATE TABLE permissions (id TEXT PRIMARY KEY);
INSERT INTO permissions VALUES ('view_original'), ('download_original'), ('view_processed'),
    ('edit_document'), ('restore_identity'), ('delete_document'), ('manage_project_members');
CREATE TABLE users (
    username TEXT PRIMARY KEY,
    display_name TEXT NOT NULL,
    password_hash TEXT,
    role TEXT NOT NULL REFERENCES roles(id),
    state TEXT NOT NULL DEFAULT 'active' CHECK (state IN ('active','suspended','removed')),
    CHECK ((state = 'removed') = (password_hash IS NULL))
);
CREATE TABLE invitations (
    id TEXT PRIMARY KEY,
    token_hash TEXT NOT NULL UNIQUE,
    role TEXT NOT NULL REFERENCES roles(id) CHECK (role <> 'admin'),
    expires_at INTEGER NOT NULL
);
CREATE INDEX invitations_expiry ON invitations(expires_at);
CREATE TABLE sessions (
    token_hash TEXT PRIMARY KEY,
    username TEXT NOT NULL REFERENCES users(username),
    expires_at INTEGER NOT NULL
);
CREATE INDEX sessions_owner ON sessions(username);
CREATE INDEX sessions_expiry ON sessions(expires_at);
CREATE TABLE clients (
    id TEXT PRIMARY KEY,
    office_id INTEGER NOT NULL DEFAULT 1 REFERENCES offices(id),
    name TEXT NOT NULL,
    archived_at INTEGER
);
CREATE INDEX clients_by_name ON clients(office_id, name);
CREATE TABLE projects (
    id TEXT PRIMARY KEY,
    client_id TEXT NOT NULL REFERENCES clients(id),
    name TEXT NOT NULL,
    archived_at INTEGER,
    UNIQUE(client_id, name)
);
CREATE TABLE project_memberships (
    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    username TEXT NOT NULL REFERENCES users(username),
    PRIMARY KEY(project_id, username)
);
CREATE INDEX project_memberships_user ON project_memberships(username);
CREATE TABLE project_permissions (
    project_id TEXT NOT NULL,
    username TEXT NOT NULL,
    permission TEXT NOT NULL REFERENCES permissions(id),
    PRIMARY KEY(project_id, username, permission),
    FOREIGN KEY(project_id, username) REFERENCES project_memberships(project_id, username) ON DELETE CASCADE
);
CREATE TABLE documents (
    id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL REFERENCES projects(id),
    name TEXT NOT NULL,
    archived_at INTEGER
);
CREATE INDEX documents_project_name ON documents(project_id, name);
CREATE TABLE document_revisions (
    document_id TEXT NOT NULL REFERENCES documents(id),
    revision INTEGER NOT NULL CHECK (revision > 0),
    author TEXT NOT NULL REFERENCES users(username),
    created_at INTEGER NOT NULL,
    PRIMARY KEY(document_id, revision)
);
CREATE TABLE document_content (
    document_id TEXT NOT NULL,
    revision INTEGER NOT NULL,
    kind TEXT NOT NULL CHECK (kind IN ('original','extracted','processed','restoration')),
    sha256 BLOB NOT NULL CHECK (length(sha256) = 32),
    payload BLOB NOT NULL CHECK (length(payload) <= 104857600),
    PRIMARY KEY(document_id, revision, kind),
    FOREIGN KEY(document_id, revision) REFERENCES document_revisions(document_id, revision) ON DELETE CASCADE
);
CREATE TABLE identities (
    project_id TEXT NOT NULL REFERENCES projects(id),
    id TEXT NOT NULL,
    category TEXT NOT NULL,
    PRIMARY KEY(project_id, id)
);
CREATE TABLE identity_aliases (
    project_id TEXT NOT NULL,
    identity_id TEXT NOT NULL,
    alias TEXT NOT NULL,
    PRIMARY KEY(project_id, identity_id, alias),
    FOREIGN KEY(project_id, identity_id) REFERENCES identities(project_id, id) ON DELETE CASCADE
);
CREATE TABLE pseudonym_mappings (
    project_id TEXT NOT NULL,
    identity_id TEXT NOT NULL,
    token TEXT NOT NULL,
    PRIMARY KEY(project_id, identity_id),
    UNIQUE(project_id, token),
    FOREIGN KEY(project_id, identity_id) REFERENCES identities(project_id, id)
);
CREATE TABLE audit_events (
    id INTEGER PRIMARY KEY,
    occurred_at INTEGER NOT NULL,
    actor TEXT REFERENCES users(username),
    event TEXT NOT NULL
);
CREATE INDEX audit_events_time ON audit_events(occurred_at, id);
CREATE TRIGGER audit_events_retention AFTER INSERT ON audit_events
BEGIN
    DELETE FROM audit_events WHERE id <= NEW.id - 10000;
END;
CREATE TABLE office_settings (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE backup_metadata (
    id TEXT PRIMARY KEY,
    created_at INTEGER NOT NULL,
    created_by TEXT NOT NULL REFERENCES users(username),
    sha256 BLOB NOT NULL CHECK (length(sha256) = 32)
);
