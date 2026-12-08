-- Cloudflare D1 schema for historical research OHLCV bars.
-- This migration is intentionally empty of sample prices. No rows are inserted.
-- Every stored observation must retain provider source, canonical UTC event
-- time, canonical UTC retrieval time, historical status and valid OHLCV.
--
-- One source is stored per (symbol, interval, timestamp). Re-ingesting the same
-- candle updates that row; different providers cannot create duplicate candles.

CREATE TABLE IF NOT EXISTS research_ohlcv_bars (
  symbol TEXT NOT NULL CHECK (length(trim(symbol)) > 0),
  interval TEXT NOT NULL CHECK (interval IN ('15m', '1h', '4h', '1d')),
  timestamp TEXT NOT NULL CHECK (
    timestamp = strftime('%Y-%m-%dT%H:%M:%fZ', timestamp)
  ),
  retrieved_at TEXT NOT NULL CHECK (
    retrieved_at = strftime('%Y-%m-%dT%H:%M:%fZ', retrieved_at)
  ),
  open REAL NOT NULL CHECK (open > 0),
  high REAL NOT NULL CHECK (high > 0),
  low REAL NOT NULL CHECK (low > 0),
  close REAL NOT NULL CHECK (close > 0),
  volume REAL NOT NULL CHECK (volume >= 0),
  source TEXT NOT NULL CHECK (length(trim(source)) > 0),
  status TEXT NOT NULL CHECK (status = 'historical'),
  CHECK (high >= max(open, low, close)),
  CHECK (low <= min(open, high, close)),
  CHECK (retrieved_at >= timestamp),
  PRIMARY KEY (symbol, interval, timestamp)
);

CREATE INDEX IF NOT EXISTS research_ohlcv_bars_lookup
  ON research_ohlcv_bars (symbol, interval, timestamp DESC);
