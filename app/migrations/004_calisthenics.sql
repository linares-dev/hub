CREATE TABLE IF NOT EXISTS cali_sessions (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  date TEXT NOT NULL,
  kind TEXT NOT NULL CHECK (kind IN ('assessment','workout')),
  focus TEXT,
  bodyweight_kg REAL,
  notes TEXT,
  created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ','now'))
);
CREATE INDEX IF NOT EXISTS idx_cali_sessions_date ON cali_sessions(date);
CREATE TABLE IF NOT EXISTS cali_sets (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  session_id INTEGER NOT NULL REFERENCES cali_sessions(id) ON DELETE CASCADE,
  movement TEXT NOT NULL,
  set_no INTEGER NOT NULL DEFAULT 1,
  reps INTEGER,
  seconds INTEGER,
  added_g INTEGER NOT NULL DEFAULT 0,
  CHECK ((reps IS NOT NULL AND seconds IS NULL) OR (reps IS NULL AND seconds IS NOT NULL))
);
CREATE INDEX IF NOT EXISTS idx_cali_sets_movement ON cali_sets(movement, session_id)
