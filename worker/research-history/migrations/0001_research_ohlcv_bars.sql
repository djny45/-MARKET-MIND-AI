-- Cloudflare D1 schema for historical research OHLCV bars.
-- This migration is intentionally empty of sample prices. No rows are inserted.
-- Every stored observation must retain provider source, event time, retrieval
-- time, historical status and finite OHLCV values.

CREATE TABLE IF NOT EXISTS research_ohlcv_bars (
  symbol TEXT NOT NULL,
  interval TEXT NOT NULL,
  timestamp TEXT NOT NULL,
  retrieved_at TEXT NOT NULL,
  open REAL NOT NULL,
  high REAL NOT NULL,
  low REAL NOT NULL,
  close REAL NOT NULL,
  volume REAL NOT NULL,
  source TEXT NOT NULL,
  status TEXT NOT NULL CHECK (status = 'historical'),
  PRIMARY KEY (symbol, interval, timestamp, source)
);

CREATE INDEX IF NOT EXISTS research_ohlcv_bars_lookup
  ON research_ohlcv_bars (symbol, interval, timestamp DESC);
