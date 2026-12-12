CREATE TABLE IF NOT EXISTS ytmp3_jobs (
  id TEXT PRIMARY KEY,
  video_id TEXT NOT NULL,
  url TEXT NOT NULL,
  bitrate INTEGER NOT NULL,
  status TEXT NOT NULL CHECK (status IN ('queued','running','done','error','cancelled','expired')),
  progress REAL NOT NULL DEFAULT 0,
  title TEXT,
  filename TEXT,
  error TEXT,
  created_at TEXT NOT NULL,
  started_at TEXT,
  finished_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_ytmp3_status ON ytmp3_jobs(status, created_at)
