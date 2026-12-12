/** Shared Worker contract constants. Not an entry module. */
export const ALLOWED_INTERVALS = ["15m", "1h", "4h", "1d"] as const;
export const SYMBOL_PATTERN = /^[A-Z0-9]{2,10}(?:\/[A-Z0-9]{2,10})?$/;
export const MAX_ROWS_PER_SYMBOL = 500;
