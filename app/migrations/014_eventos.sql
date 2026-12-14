-- Eventos tech: CTFs (online y presenciales en Barcelona), hackathons y actividades tech de Barcelona.
CREATE TABLE IF NOT EXISTS eventos_items (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  uid TEXT NOT NULL UNIQUE,
  source TEXT NOT NULL,
  kind TEXT NOT NULL,                 -- ctf | hackathon | actividad
  title TEXT NOT NULL,
  url TEXT,
  starts_at TEXT,                     -- ISO UTC
  ends_at TEXT,
  location TEXT,
  online INTEGER NOT NULL DEFAULT 0,
  organizer TEXT,
  status TEXT NOT NULL,               -- match | discarded
  score INTEGER NOT NULL DEFAULT 0,
  reasons TEXT NOT NULL DEFAULT '[]',
  flags TEXT NOT NULL DEFAULT '[]',
  extra TEXT NOT NULL DEFAULT '{}',
  state TEXT NOT NULL DEFAULT 'new',  -- new | seen | dismissed
  follow INTEGER NOT NULL DEFAULT 0,  -- 1 = recordatorio 24 h antes
  first_seen TEXT NOT NULL,
  last_seen TEXT NOT NULL,
  notified_at TEXT,
  reminded_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_eventos_view ON eventos_items(status, kind, state, starts_at);
CREATE TABLE IF NOT EXISTS eventos_runs (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  source TEXT NOT NULL,
  ran_at TEXT NOT NULL,
  fetched INTEGER NOT NULL DEFAULT 0,
  topic INTEGER NOT NULL DEFAULT 0,
  matches INTEGER NOT NULL DEFAULT 0,
  discarded INTEGER NOT NULL DEFAULT 0,
  new_matches INTEGER NOT NULL DEFAULT 0,
  error TEXT
);
CREATE INDEX IF NOT EXISTS idx_eventos_runs_source ON eventos_runs(source, id);
