-- Quitar fondo: trabajos de procesado. Los ficheros viven en TMP_DIR/bgremove/<id>/ y se borran al caducar (BG_TTL_MINUTES).
CREATE TABLE IF NOT EXISTS bg_jobs (
  id TEXT PRIMARY KEY,
  name TEXT NOT NULL,
  status TEXT NOT NULL CHECK (status IN ('queued','running','done','failed')),
  method TEXT NOT NULL,
  used_method TEXT,
  params TEXT NOT NULL DEFAULT '{}',
  error TEXT,
  hint TEXT,
  quality TEXT,
  attempts TEXT,
  width INTEGER,
  height INTEGER,
  in_kind TEXT NOT NULL,
  in_size INTEGER NOT NULL,
  out_size INTEGER,
  created_at TEXT NOT NULL,
  started_at TEXT,
  finished_at TEXT,
  expires_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_bg_jobs_expires ON bg_jobs(expires_at);
