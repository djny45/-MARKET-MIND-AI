# MARKET-MIND-AI — Five-Market Data Health Monitor

This n8n export checks the read-only five-market terminal snapshot and classifies data quality across US equities, India equities, FX, crypto, and commodities.

## Workflow

`Manual Trigger → GET /api/terminal/five-market?refresh=true → Validate Five-Market Snapshot`

The HTTP Request node reads the backend. The Code node validates the response locally and returns one summary object containing per-market counts and a top-level status.

## Import and configure

1. Import `market-mind-data-health-monitor.json` into your n8n instance.
2. Set the n8n environment variable `MARKET_MIND_API_BASE_URL` to the backend base URL reachable from n8n (for example, `https://your-api.example`, without a trailing slash).
3. Confirm that n8n can reach the backend endpoint.
4. Run the workflow manually and inspect the Code node output.
5. Keep the imported workflow inactive until endpoint access, provider rate limits, and the expected output have been verified in your environment.

The export intentionally has `active: false` and contains no schedule trigger, credentials, notifications, or write actions. It does not activate itself when imported.

## Status meanings

- `live_or_delayed_data_available`: every market has fresh, valid live or delayed data.
- `historical_data_available`: all five markets have valid non-stale historical observations only.
- `mixed_data_freshness`: historical-only and fresh live/delayed market groups are mixed.
- `stale_or_mixed` (per market) and top-level `attention_required`: stale or unavailable quotes are present.
- `invalid`: malformed data, duplicate/unexpected market groups, invalid prices, invalid timestamp, or a failed research-only execution boundary.

A quote labelled `LIVE` or `DELAYED` is not accepted as fresh if its `stale` flag is true.

## Rate-limit note

The request uses `refresh=true`, which bypasses the backend's short snapshot cache. Use manual runs while validating. Do not add a frequent schedule until provider limits and the actual runtime cost are understood. The workflow reports the data it receives; it does not make a stale provider feed live.

## Validation

Run the isolated Code-node fixture checks from the repository root:

```bash
node automation/n8n/test_market_mind_data_health_monitor.mjs
```

The test harness executes only the pure validation Code node against local fixtures in a restricted VM context. It does not make network requests or use credentials.

## Verification boundary

The repository CI check currently reports the export as structurally valid, and all 10 isolated Code-node fixture cases pass. This verifies the workflow JSON shape and the validator's behavior against local fixtures; it does **not** prove that the workflow has been imported or executed by a live n8n instance. Runtime verification remains pending.

The endpoint path is implemented by the backend as `GET /api/terminal/five-market`. The `refresh=true` option bypasses its short in-process snapshot cache, so keep this workflow manual during initial validation. Do not treat a successful workflow validation as evidence that upstream providers are returning live prices: inspect each quote's source, timestamp, status and stale flag in the result.
