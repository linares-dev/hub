-- Radar: perfil por categorías (nunca datos personales), elementos encontrados con su veredicto y registro de ejecuciones.
CREATE TABLE IF NOT EXISTS radar_profile (
  key TEXT PRIMARY KEY,
  value TEXT NOT NULL,                -- JSON
  updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS radar_items (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  uid TEXT NOT NULL UNIQUE,           -- fuente:identificador (evita duplicados entre ejecuciones)
  source TEXT NOT NULL,
  kind TEXT NOT NULL,                 -- plazas | ayudas | formacion
  title TEXT NOT NULL,
  url TEXT,
  org TEXT,
  published TEXT,
  deadline TEXT,
  status TEXT NOT NULL,               -- match | discarded
  score INTEGER NOT NULL DEFAULT 0,
  reasons TEXT NOT NULL DEFAULT '[]', -- JSON: por qué entra o se descarta
  flags TEXT NOT NULL DEFAULT '[]',   -- JSON: requisitos que debes comprobar tú
  extra TEXT NOT NULL DEFAULT '{}',   -- JSON: grupo, titulación, modalidad…
  state TEXT NOT NULL DEFAULT 'new',  -- new | seen | dismissed
  first_seen TEXT NOT NULL,
  last_seen TEXT NOT NULL,
  notified_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_radar_items_view ON radar_items(status, kind, state, first_seen);
CREATE TABLE IF NOT EXISTS radar_runs (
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
CREATE INDEX IF NOT EXISTS idx_radar_runs_source ON radar_runs(source, id);
