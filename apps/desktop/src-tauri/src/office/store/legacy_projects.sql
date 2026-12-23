DROP TABLE projects;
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
