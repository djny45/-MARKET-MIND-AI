-- Cloudflare D1 schema for historical research OHLCV bars.
-- This migration is intentionally empty of sample prices. No rows are inserted.
-- Every stored observation must retain provider source, canonical UTC event
-- time, canonical UTC retrieval time, historical status and valid OHLCV.
--
-- One observation is stored per (symbol, interval, timestamp, source).
-- Re-ingesting the same provider candle updates that row; different providers
-- retain separate observations and cannot overwrite one another.

CREATE TABLE IF NOT EXISTS research_ohlcv_bars (
  symbol TEXT NOT NULL CHECK (length(trim(symbol)) > 0),
  interval TEXT NOT NULL CHECK (interval IN ('15m', '1h', '4h', '1d')),
  timestamp TEXT NOT NULL CHECK (
    timestamp IS NOT NULL
    AND timestamp IS strftime('%Y-%m-%dT%H:%M:%fZ', timestamp)
  ),
  retrieved_at TEXT NOT NULL CHECK (
    retrieved_at IS NOT NULL
    AND retrieved_at IS strftime('%Y-%m-%dT%H:%M:%fZ', retrieved_at)
  ),
  open REAL NOT NULL CHECK (open > 0 AND open < 9e999),
  high REAL NOT NULL CHECK (high > 0 AND high < 9e999),
  low REAL NOT NULL CHECK (low > 0 AND low < 9e999),
  close REAL NOT NULL CHECK (close > 0 AND close < 9e999),
  volume REAL NOT NULL CHECK (volume >= 0 AND volume < 9e999),
  source TEXT NOT NULL CHECK (length(trim(source)) > 0),
  status TEXT NOT NULL CHECK (status = 'historical'),
  CHECK (high >= max(open, low, close)),
  CHECK (low <= min(open, high, close)),
  CHECK (retrieved_at >= timestamp),
  PRIMARY KEY (symbol, interval, timestamp, source)
);

CREATE INDEX IF NOT EXISTS research_ohlcv_bars_lookup
  ON research_ohlcv_bars (symbol, interval, timestamp DESC);
