CREATE TABLE IF NOT EXISTS exp_categories (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  name TEXT NOT NULL UNIQUE COLLATE NOCASE,
  kind TEXT NOT NULL CHECK (kind IN ('income','expense')),
  fixed INTEGER NOT NULL DEFAULT 0
);
INSERT OR IGNORE INTO exp_categories(name, kind, fixed) VALUES
  ('Nómina','income',0), ('Otros ingresos','income',0),
  ('Vivienda','expense',1), ('Suministros','expense',1), ('Seguros','expense',1), ('Suscripciones','expense',1),
  ('Alimentación','expense',0), ('Transporte','expense',0), ('Ocio','expense',0), ('Salud','expense',0), ('Compras','expense',0), ('Otros gastos','expense',0);
CREATE TABLE IF NOT EXISTS exp_subscriptions (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  name TEXT NOT NULL,
  amount_cents INTEGER NOT NULL CHECK (amount_cents > 0),
  category_id INTEGER NOT NULL REFERENCES exp_categories(id),
  period TEXT NOT NULL CHECK (period IN ('week','month','quarter','year')),
  next_due TEXT NOT NULL,
  anchor_day INTEGER NOT NULL,
  active INTEGER NOT NULL DEFAULT 1,
  auto_post INTEGER NOT NULL DEFAULT 1,
  in_calendar INTEGER NOT NULL DEFAULT 0,
  notes TEXT,
  created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ','now'))
);
CREATE TABLE IF NOT EXISTS exp_transactions (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  date TEXT NOT NULL,
  amount_cents INTEGER NOT NULL CHECK (amount_cents > 0),
  kind TEXT NOT NULL CHECK (kind IN ('income','expense')),
  category_id INTEGER NOT NULL REFERENCES exp_categories(id),
  description TEXT,
  subscription_id INTEGER REFERENCES exp_subscriptions(id) ON DELETE SET NULL,
  created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ','now')),
  UNIQUE (subscription_id, date)
);
CREATE INDEX IF NOT EXISTS idx_exp_tx_date ON exp_transactions(date);
CREATE INDEX IF NOT EXISTS idx_exp_tx_cat ON exp_transactions(category_id)
