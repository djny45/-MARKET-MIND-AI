/**
 * Data-source registry for the terminal's market data.
 *
 * Every entry is a keyless public endpoint (or explicitly marked as needing a
 * key). Probing is done server-side (/api/sources/probe) because browser
 * fetches hit CORS walls on these hosts. Nothing here is a trading endpoint:
 * quotes, books, klines, FX rates and on-chain pool data only.
 */
export type SourceKind =
  | "ohlcv"
  | "quote"
  | "depth"
  | "ticker"
  | "ws"
  | "fx"
  | "onchain"
  | "docs"
  | "macro";

export type DataSource = {
  id: string;
  name: string;
  url: string;
  kind: SourceKind;
  /** true when the provider requires credentials (not keyless). */
  requiresKey: boolean;
  /** What the terminal uses it for. */
  feeds: string;
  note?: string;
};

export const DATA_SOURCES: DataSource[] = [
  { id: "yahoo-chart", name: "Yahoo chart (AAPL 1d/1mo)", url: "https://query1.finance.yahoo.com/v8/finance/chart/AAPL?interval=1d&range=1mo", kind: "ohlcv", requiresKey: false, feeds: "historic OHLCV fallback for equity/ETF symbols" },
  { id: "yahoo-quote", name: "Yahoo quote (5 symbols)", url: "https://query1.finance.yahoo.com/v7/finance/quote?symbols=AAPL,RELIANCE.NS,BTC-USD,USDINR=X,GC=F", kind: "quote", requiresKey: false, feeds: "spot quotes incl. RELIANCE.NS and USDINR=X", note: "often rate-limits (HTTP 429) without a crumb/cookie" },
  { id: "binance-depth", name: "Binance depth BTCUSDT", url: "https://data-api.binance.vision/api/v3/depth?symbol=BTCUSDT&limit=1000", kind: "depth", requiresKey: false, feeds: "L2 book → liquidity profile / delta ladder" },
  { id: "binance-klines", name: "Binance klines BTCUSDT 1m", url: "https://data-api.binance.vision/api/v3/klines?symbol=BTCUSDT&interval=1m", kind: "ohlcv", requiresKey: false, feeds: "1m bars → TPO / pattern scan" },
  { id: "binance-ticker", name: "Binance 24hr ticker", url: "https://data-api.binance.vision/api/v3/ticker/24hr", kind: "ticker", requiresKey: false, feeds: "24h stats across spot pairs" },
  { id: "binance-ws", name: "Binance depth stream 100ms", url: "wss://stream.binance.com:9443/ws/btcusdt@depth@100ms", kind: "ws", requiresKey: false, feeds: "low-latency book updates (socket)" },
  { id: "coinbase-ws", name: "Coinbase exchange WS", url: "wss://ws-feed.exchange.coinbase.com", kind: "ws", requiresKey: false, feeds: "crypto books/trades (socket)" },
  { id: "bybit-ws", name: "Bybit spot WS", url: "wss://stream.bybit.com/v5/public/spot", kind: "ws", requiresKey: false, feeds: "crypto books/trades (socket)" },
  { id: "okx-ws", name: "OKX public WS", url: "wss://ws.okx.com:8443/ws/v5/public", kind: "ws", requiresKey: false, feeds: "crypto books/trades (socket)" },
  { id: "coingecko", name: "CoinGecko simple price", url: "https://api.coingecko.com/api/v3/simple/price?ids=bitcoin,ethereum&vs_currencies=usd,inr", kind: "quote", requiresKey: false, feeds: "BTC/ETH in USD and INR" },
  { id: "dexscreener", name: "DexScreener pair", url: "https://api.dexscreener.com/latest/dex/pairs/ethereum/0x88e6a0c2ddd26feeb64f039a2c41296fcb3f5640", kind: "onchain", requiresKey: false, feeds: "DEX pair price/volume/liquidity" },
  { id: "geckoterminal", name: "GeckoTerminal pool", url: "https://api.geckoterminal.com/api/v2/networks/eth/pools/0x88e6a0c2ddd26feeb64f039a2c41296fcb3f5640", kind: "onchain", requiresKey: false, feeds: "pool OHLCV/availability for the WETH pair" },
  { id: "nse-home", name: "NSE site", url: "https://www.nseindia.com", kind: "docs", requiresKey: false, feeds: "India reference only (bhavcopy/quotes need session cookies)", note: "API calls normally return 403 without a session cookie" },
  { id: "nse-quote", name: "NSE quote-equity RELIANCE", url: "https://www.nseindia.com/api/quote-equity?symbol=RELIANCE&section=trade_info", kind: "quote", requiresKey: false, feeds: "NSE quote/trade info", note: "403 without cookies/User-Agent handshake" },
  { id: "nse-options", name: "NSE option chain NIFTY", url: "https://www.nseindia.com/api/option-chain-indices?symbol=NIFTY", kind: "quote", requiresKey: false, feeds: "NIFTY option chain", note: "301/403 without session cookies" },
  { id: "dhan-docs", name: "Dhan HQ API docs", url: "https://dhanhq.co/docs/v2/", kind: "docs", requiresKey: true, feeds: "India market data/orders (key required)" },
  { id: "shoonya-docs", name: "Shoonya (Finvasia) API docs", url: "https://shoonya.com/api-documentation", kind: "docs", requiresKey: true, feeds: "India market data/orders (key required)" },
  { id: "alpaca-quote", name: "Alpaca latest quote AAPL", url: "https://data.alpaca.markets/v2/stocks/AAPL/quotes/latest", kind: "quote", requiresKey: true, feeds: "US quotes (key required)" },
  { id: "alpaca-ws", name: "Alpaca IEX stream", url: "wss://stream.data.alpaca.markets/v2/iex", kind: "ws", requiresKey: true, feeds: "US real-time IEX quotes (key required)" },
  { id: "databento", name: "Databento", url: "https://databento.com", kind: "docs", requiresKey: true, feeds: "paid historical/L1 data (key required)" },
  { id: "oanda", name: "OANDA v20 instruments", url: "https://developer.oanda.com/rest-live-v20/instrument-ep/", kind: "docs", requiresKey: true, feeds: "FX/forex data (key required)" },
  { id: "fred", name: "FRED DCOILWTICO CSV", url: "https://fred.stlouisfed.org/graph/fredgraph.csv?id=DCOILWTICO", kind: "macro", requiresKey: false, feeds: "WTI crude oil price series" },
  { id: "frankfurter", name: "Frankfurter FX (USD→INR,EUR)", url: "https://api.frankfurter.app/latest?from=USD&to=INR,EUR", kind: "fx", requiresKey: false, feeds: "USDINR / USEUR reference rates" },
  { id: "er-api", name: "open.er-api latest USD", url: "https://open.er-api.com/v6/latest/USD", kind: "fx", requiresKey: false, feeds: "broad FX reference rates" },
  { id: "dukascopy-tick", name: "Dukascopy tick bid5 (EURUSD 2026-01-01 00h)", url: "https://datafeed.dukascopy.com/datafeed/EURUSD/2026/00/01/00h_ticks.bi5", kind: "ohlcv", requiresKey: false, feeds: "historical tick bytes (needs decompression/format parsing)" },
];

export type SourceStatus = {
  id: string;
  name: string;
  url: string;
  kind: SourceKind;
  requiresKey: boolean;
  feeds: string;
  state: "key_required" | "probed" | "skipped";
  httpStatus?: number;
  ok?: boolean;
  detail?: string;
};
