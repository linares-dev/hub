-- Caché de respuestas externas, contador de uso de APIs y módulo FC Barcelona.
CREATE TABLE IF NOT EXISTS http_cache (
  key TEXT PRIMARY KEY,
  url TEXT NOT NULL,
  fetched_at TEXT NOT NULL,
  status INTEGER NOT NULL,
  body BLOB NOT NULL
);
CREATE TABLE IF NOT EXISTS api_usage (
  day TEXT NOT NULL,
  source TEXT NOT NULL,
  n INTEGER NOT NULL DEFAULT 0,
  PRIMARY KEY (day, source)
);
CREATE TABLE IF NOT EXISTS source_status (
  source TEXT PRIMARY KEY,
  last_ok TEXT,
  last_error TEXT,
  last_error_at TEXT,
  detail TEXT
);
CREATE TABLE IF NOT EXISTS fcb_matches (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  uid TEXT NOT NULL UNIQUE,
  ext_ts TEXT, ext_fd TEXT, ext_af TEXT,
  competition TEXT NOT NULL,
  competition_name TEXT NOT NULL,
  season TEXT,
  round TEXT,
  home TEXT NOT NULL,
  away TEXT NOT NULL,
  fcb_home INTEGER NOT NULL,
  kickoff TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'scheduled' CHECK (status IN ('scheduled','live','finished','postponed','cancelled')),
  home_score INTEGER,
  away_score INTEGER,
  venue TEXT,
  sequence INTEGER NOT NULL DEFAULT 0,
  last_modified TEXT NOT NULL,
  source TEXT NOT NULL,
  updated_at TEXT NOT NULL,
  lineup TEXT,
  spoiler INTEGER,
  n_pre INTEGER NOT NULL DEFAULT 0,
  n_lineup INTEGER NOT NULL DEFAULT 0,
  n_start INTEGER NOT NULL DEFAULT 0,
  n_final INTEGER NOT NULL DEFAULT 0,
  goals_seen INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS idx_fcb_matches_kick ON fcb_matches(kickoff);
CREATE TABLE IF NOT EXISTS fcb_events (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  match_id INTEGER NOT NULL REFERENCES fcb_matches(id) ON DELETE CASCADE,
  minute TEXT NOT NULL DEFAULT '',
  kind TEXT NOT NULL,
  team TEXT NOT NULL DEFAULT '',
  player TEXT NOT NULL DEFAULT '',
  detail TEXT NOT NULL DEFAULT '',
  UNIQUE (match_id, minute, kind, team, player)
);
CREATE TABLE IF NOT EXISTS fcb_standings (
  competition TEXT NOT NULL,
  season TEXT NOT NULL,
  team TEXT NOT NULL,
  rank INTEGER NOT NULL,
  played INTEGER, won INTEGER, draw INTEGER, lost INTEGER, gf INTEGER, ga INTEGER, points INTEGER,
  source TEXT NOT NULL,
  partial INTEGER NOT NULL DEFAULT 0,
  updated_at TEXT NOT NULL,
  PRIMARY KEY (competition, season, team)
);
CREATE TABLE IF NOT EXISTS fcb_squad (
  key TEXT PRIMARY KEY,
  name TEXT NOT NULL,
  position TEXT,
  number TEXT,
  nationality TEXT,
  birth TEXT,
  availability TEXT,
  availability_note TEXT,
  stats TEXT,
  source TEXT NOT NULL,
  updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS fcb_news (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  url TEXT NOT NULL UNIQUE,
  title TEXT NOT NULL,
  published TEXT,
  source TEXT NOT NULL,
  fetched_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS fcb_cal_tokens (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  name TEXT NOT NULL,
  token_hash TEXT NOT NULL UNIQUE,
  created_at TEXT NOT NULL,
  last_used_at TEXT,
  last_ip TEXT,
  revoked_at TEXT
);
CREATE TABLE IF NOT EXISTS fcb_coverage (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  ts TEXT NOT NULL,
  match_uid TEXT,
  what TEXT NOT NULL,
  source TEXT NOT NULL,
  ok INTEGER NOT NULL,
  note TEXT
);
CREATE INDEX IF NOT EXISTS idx_fcb_coverage ON fcb_coverage(ts);
