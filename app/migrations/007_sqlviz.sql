-- Esquema SQL: scripts subidos (solo texto; nunca se ejecutan) y su análisis.
CREATE TABLE IF NOT EXISTS sql_scripts (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  name TEXT NOT NULL,
  sha256 TEXT NOT NULL UNIQUE,
  size INTEGER NOT NULL,
  dialect TEXT NOT NULL,
  tables_n INTEGER NOT NULL,
  relations_n INTEGER NOT NULL,
  content TEXT NOT NULL,
  schema_json TEXT NOT NULL,
  created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ','now'))
);
