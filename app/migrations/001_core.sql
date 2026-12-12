-- Ajustes clave/valor del Hub (zona horaria, preferencias). Cada módulo añade sus tablas en su propia migración.
CREATE TABLE IF NOT EXISTS settings (
  key TEXT PRIMARY KEY,
  value TEXT NOT NULL,
  updated_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ','now'))
);
