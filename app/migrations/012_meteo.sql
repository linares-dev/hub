-- Meteo: estaciones de esquí configurables, última previsión guardada, estado de fuentes y diario de esquí.
CREATE TABLE IF NOT EXISTS meteo_stations (
  id TEXT PRIMARY KEY,
  name TEXT NOT NULL,
  country TEXT NOT NULL,
  lat REAL NOT NULL,
  lon REAL NOT NULL,
  elev INTEGER NOT NULL,                 -- altitud de referencia (m) para la previsión de nieve
  region_cc TEXT NOT NULL,               -- fichero EAWS del que sale el peligro de aludes (ES-CT, ES-CT-L, AD, FR, AT-07, CH, IT-23)
  region_id TEXT NOT NULL,               -- microrregión EAWS que contiene a la estación (calculada con la geometría oficial)
  link TEXT NOT NULL,
  powder_alert INTEGER NOT NULL DEFAULT 0,
  enabled INTEGER NOT NULL DEFAULT 1,
  sort INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS meteo_forecast (
  station_id TEXT PRIMARY KEY,
  fetched_at TEXT NOT NULL,
  data TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS meteo_state (
  key TEXT PRIMARY KEY,
  value TEXT NOT NULL,
  updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS ski_days (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  day TEXT NOT NULL,
  station_name TEXT NOT NULL,
  conditions TEXT NOT NULL DEFAULT 'sin_dato',
  rating INTEGER,
  spend_cents INTEGER NOT NULL DEFAULT 0,
  notes TEXT NOT NULL DEFAULT '',
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_ski_days_day ON ski_days(day);
