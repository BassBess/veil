CREATE TABLE office_devices (
    id TEXT PRIMARY KEY,
    token_hash TEXT NOT NULL UNIQUE,
    username TEXT REFERENCES users(username),
    display_name TEXT NOT NULL,
    device_name TEXT NOT NULL,
    state TEXT NOT NULL CHECK (state IN ('pending','approved','declined','revoked')),
    expires_at INTEGER NOT NULL,
    CHECK (state <> 'approved' OR username IS NOT NULL)
);
CREATE INDEX office_devices_user ON office_devices(username);

CREATE TABLE office_device_sessions (
    token_hash TEXT PRIMARY KEY REFERENCES sessions(token_hash) ON DELETE CASCADE,
    device_id TEXT NOT NULL REFERENCES office_devices(id) ON DELETE CASCADE
);
CREATE INDEX office_device_sessions_device ON office_device_sessions(device_id);
