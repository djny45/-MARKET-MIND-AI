# Public data backup sources

Verified on **2026-12-06** from the deployment host. This catalogue answers one
question: if a primary provider is down or rate-limited, which **public,
keyless** sources can keep the platform useful without fabricating data?

The registry lives in `backend/app/public_data_backups.py`. It exposes:

- `GET /api/intelligence/backup-sources` — static catalogue, no network I/O.
- `GET /api/intelligence/backup-sources/probe` — bounded, concurrent
  reachability check. Reachability is **not** an entitlement or a price feed.
- `POST /api/terminal/bars/ingest?...&fallback=true` — primary provider first,
  then the verified backup adapter. The response always names the source that
  actually produced the bars.
- `GET /api/intelligence/backup/commodities?symbol=GC=F` — explicit listed
  futures quote from Yahoo, never a spot substitute.
- `GET /api/intelligence/macro/backup?source=worldbank|imf|treasury` — keyless
  official macro series with published period labels.

Every backup observation is labelled `HISTORICAL`. None of these sources is
attested, so none may claim `LIVE` or `DELAYED`. A failed source returns or
raises an explicit error; no price is synthesized.

## Verified keyless sources

| Category | Source | Representative endpoint | Data | Probe |
|---|---|---|---|---|
| Forex | Frankfurter (ECB-derived) | `https://api.frankfurter.app/latest` | Daily reference rates, history | 200 |
| Forex | open.er-api.com | `https://open.er-api.com/v6/latest/USD` | Aggregated reference rates | 200 |
| Crypto | Binance public | `https://api.binance.com/api/v3/klines` | Spot klines **with volume** | 200 |
| Crypto | KuCoin public | `https://api.kucoin.com/api/v1/market/candles` | Spot candles | 200 |
| Crypto | Bitfinex public | `https://api-pub.bitfinex.com/v2/candles` | Spot candles | 200 |
| Crypto | CoinPaprika | `https://api.coinpaprika.com/v1/tickers/btc-bitcoin` | Ticker + metadata | 200 |
| Crypto | CoinGecko | `https://api.coingecko.com/api/v3/simple/price` | Existing primary quotes/OHLC | 200 |
| Commodities | Yahoo Finance futures | `https://query1.finance.yahoo.com/v8/finance/chart/GC=F` | `GC=F`, `SI=F`, `CL=F` bars | 200 |
| Equities | Yahoo Finance chart | `https://query1.finance.yahoo.com/v8/finance/chart/AAPL` | US/India bars | 200 |
| Equities | Stooq | `https://stooq.com/q/d/l/?s=aapl.us&i=d` | Daily CSV *when served* | 200 |
| Macro | World Bank | `https://api.worldbank.org/v2/country/US/indicator/NY.GDP.MKTP.CD` | Annual macro series | 200 |
| Macro | IMF DataMapper | `https://www.imf.org/external/datamapper/api/v1/NGDP_RPCH` | Annual macro series | 200 |
| Macro | US Treasury Fiscal Data | `https://api.fiscaldata.treasury.gov/services/api/fiscal_service/...` | Rates and fiscal data | 200 |
| News | Federal Reserve RSS | `https://www.federalreserve.gov/feeds/press_all.xml` | Headlines/links | 200 |
| News | SEC RSS | `https://www.sec.gov/news/pressreleases.rss` | Headlines/links | 200 |

## Not usable from this host

| Source | Observed | Handling |
|---|---|---|
| CoinCap (`api.coincap.io`) | DNS failure; `rest.coincap.io/v3` returns HTTP 401 | Not registered as a backup |
| CryptoCompare (`min-api.cryptocompare.com`) | HTTP 401 without a key | Not keyless; do not use |
| Stooq CSV content | HTTP 200 but an HTML access-challenge page, not CSV | Adapter already reports an error; registry note records it |

## Implemented fallbacks

Two paths are wired now, both opt-in so the strict single-provider contract is
unchanged by default:

1. **Crypto OHLCV** — `CoinGecko` primary → `Binance` klines backup.
   Binance supplies real volume, so `volume` is no longer a `0` placeholder on
   the backup path. Historical bars are re-labelled `binance-public`.
2. **Forex daily** — `ECB EXR` primary → `Frankfurter` backup.
   Frankfurter publishes one fixing per business day; `open=high=low=close`
   represents that single fixing, never an intraday range.

```bash
# Crypto: force the primary to fail in a test, or wait for a 429 in production.
curl -X POST "http://localhost:8000/api/terminal/bars/ingest?symbol=BTCUSD&market_group=crypto&interval=1d&fallback=true"

# Forex
curl -X POST "http://localhost:8000/api/terminal/bars/ingest?symbol=EURUSD&market_group=forex&interval=1d&fallback=true"

# Explicit futures quote (spot references are refused)
curl "http://localhost:8000/api/intelligence/backup/commodities?symbol=GC=F"

# Periodic official series
curl "http://localhost:8000/api/intelligence/macro/backup?source=worldbank&country=US&indicator=NY.GDP.MKTP.CD&limit=10"
curl "http://localhost:8000/api/intelligence/macro/backup?source=imf&country=USA&indicator=NGDP_RPCH&limit=10"
curl "http://localhost:8000/api/intelligence/macro/backup?source=treasury&limit=10"
```

Library callers use `ingest_bars(..., allow_fallback=True)`. The default is
`False` so unit tests and callers that require one named provider are unaffected.

## Implemented quote and series backups

- **Commodities futures**: `yahoo_futures_quote()` maps only explicit
  contract symbols (`GC=F`, `SI=F`, `CL=F`, `BZ=F`, `NG=F`, `HG=F`). Spot and
  reference symbols such as `XAUUSD`, `WTI` and `BRENT` are deliberately
  unmapped and return `UNAVAILABLE` — a future is never substituted for spot.
  Bid/ask stay `None` because the provider payload does not publish them.
- **Macro series**: `world_bank_series()`, `imf_series()` and
  `treasury_series()` return observations keyed by the provider's own period
  label (`2024`, `2026-11-30`). No intraday `event_time` is invented for a
  periodic series; IMF values may be projections and are labelled as such.
  These three providers were also added to `markets.py` as public sources.

## Still documented but not wired

- **India equities**: Yahoo `.NS` / `.BO` is already the primary path; no
  second keyless source was verified here.
- **News**: Fed and SEC RSS are verified; additional publishers need their own
  robots/terms review.
- **Spot commodities fallback**: the SiftingIO keyed adapter remains the only
  spot/reference quote path. Do not add a futures-based fallback for it.

## Boundaries

- Keyless and publicly reachable does **not** mean unrestricted. Preserve
  provenance and verify each provider's terms before redistribution.
- Binance/KuCoin use USDT pairs; Bitfinex uses USD. A USDT pair is a USD
  *proxy*, not a USD tape, and is labelled as such.
- A reference fixing is informational; it is not an executable FX price.
- Futures bars are contract-specific. Never merge a future with spot.
- Macro series are periodic. Do not re-stamp them as current quotes.
- This catalogue proves reachability, not licensing, SLA, or completeness.
