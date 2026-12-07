SCHEMA = """
CREATE TABLE IF NOT EXISTS cards (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  status TEXT NOT NULL,
  sport TEXT,
  player_first TEXT,
  player_last TEXT,
  year TEXT,
  brand TEXT,
  set_name TEXT,
  card_number TEXT,
  parallel TEXT,
  team TEXT,
  confidence REAL,
  identity_json TEXT,
  title TEXT,
  error TEXT,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS images (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  card_id INTEGER NOT NULL REFERENCES cards(id) ON DELETE CASCADE,
  side TEXT NOT NULL,
  source_path TEXT NOT NULL UNIQUE,
  archived_path TEXT,
  created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS listings (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  card_id INTEGER NOT NULL UNIQUE REFERENCES cards(id) ON DELETE CASCADE,
  sku TEXT NOT NULL UNIQUE,
  offer_id TEXT,
  listing_id TEXT,
  start_price REAL,
  duration TEXT,
  status TEXT NOT NULL,
  raw_error TEXT,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS events (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  card_id INTEGER REFERENCES cards(id) ON DELETE SET NULL,
  kind TEXT NOT NULL,
  detail TEXT,
  created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_cards_status ON cards(status);
CREATE INDEX IF NOT EXISTS idx_images_card ON images(card_id);
"""
