-- Avisos push (ntfy), ajustes y planificador de tareas con su historial de ejecuciones.
CREATE TABLE IF NOT EXISTS app_settings (
  key TEXT PRIMARY KEY,
  value TEXT NOT NULL,
  updated_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ','now'))
);
CREATE TABLE IF NOT EXISTS notify_log (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ','now')),
  topic TEXT NOT NULL,
  kind TEXT NOT NULL DEFAULT 'normal',
  title TEXT NOT NULL,
  message TEXT NOT NULL,
  priority INTEGER NOT NULL DEFAULT 3,
  click TEXT,
  dedupe_key TEXT,
  status TEXT NOT NULL CHECK (status IN ('sent','dry-run','held','digested','suppressed','error')),
  error TEXT
);
CREATE INDEX IF NOT EXISTS idx_notify_status ON notify_log(status, id);
CREATE INDEX IF NOT EXISTS idx_notify_key ON notify_log(dedupe_key, id);
CREATE TABLE IF NOT EXISTS sched_jobs (
  name TEXT PRIMARY KEY,
  label TEXT NOT NULL,
  schedule TEXT NOT NULL,
  enabled INTEGER NOT NULL DEFAULT 1,
  last_start TEXT,
  last_end TEXT,
  last_status TEXT,
  last_error TEXT,
  last_detail TEXT,
  last_duration_ms INTEGER,
  last_ok_at TEXT,
  runs INTEGER NOT NULL DEFAULT 0,
  errors INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS sched_runs (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  name TEXT NOT NULL,
  started_at TEXT NOT NULL,
  ended_at TEXT,
  status TEXT NOT NULL,
  error TEXT,
  detail TEXT,
  trigger TEXT NOT NULL DEFAULT 'schedule'
);
CREATE INDEX IF NOT EXISTS idx_sched_runs ON sched_runs(name, id);
