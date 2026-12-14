-- Bandeja móvil <-> PC: dispositivos emparejados (token solo como hash), códigos de emparejamiento y elementos.
CREATE TABLE IF NOT EXISTS inbox_devices (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  name TEXT NOT NULL,
  token_hash TEXT NOT NULL UNIQUE,
  created_at TEXT NOT NULL,
  last_used_at TEXT,
  last_ip TEXT,
  revoked_at TEXT
);
CREATE TABLE IF NOT EXISTS inbox_pairings (
  code_hash TEXT PRIMARY KEY,
  created_at TEXT NOT NULL,
  expires_at TEXT NOT NULL,
  used_at TEXT
);
CREATE TABLE IF NOT EXISTS inbox_items (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  direction TEXT NOT NULL CHECK (direction IN ('pc2m','m2pc')),
  kind TEXT NOT NULL CHECK (kind IN ('text','link','file')),
  title TEXT NOT NULL DEFAULT '',
  body TEXT NOT NULL DEFAULT '',
  url TEXT,
  filename TEXT,
  size INTEGER NOT NULL DEFAULT 0,
  created_at TEXT NOT NULL,
  expires_at TEXT NOT NULL,
  pinned INTEGER NOT NULL DEFAULT 0,
  read_at TEXT,
  device_id INTEGER REFERENCES inbox_devices(id) ON DELETE SET NULL
);
CREATE INDEX IF NOT EXISTS idx_inbox_items_created ON inbox_items(created_at);
CREATE INDEX IF NOT EXISTS idx_inbox_items_exp ON inbox_items(expires_at, pinned);
