# Event-driven market-data health monitoring design

## Status
Design-only implementation specification. This document does not activate n8n, create a production webhook, or claim live market connectivity.

## Decision
Use event-driven ingestion/health notifications for prompt detection, plus a five-minute reconciliation pass to catch missed events, provider disconnects, stale feeds, and incomplete event windows.

## Goals
- Detect provider/feed state changes close to their occurrence.
- Reconcile all five market groups on a bounded five-minute cadence.
- Preserve the distinction between market event time and local receive time.
- Expose source, provider, venue, instrument, status, freshness, and error evidence to the terminal.
- Keep all automation read-only and idempotent.

## Non-goals
- No broker connectivity, account endpoints, order placement, order routing, wallet signing, trade execution, or autonomous financial actions.
- No fabricated live data, synthetic gap filling, or conversion of historical observations into LIVE status.
- No production n8n activation until isolated runtime testing and explicit operational approval.

## Existing foundation and gap
The repository already contains `backend/app/market_events.py` and `backend/app/market_event_quality.py`. The event store supports historical imports for trades, quotes, snapshots, deltas, funding, open interest, FX rates and liquidations; it preserves provider, venue, event/receive timestamps, status, sequence metadata and a payload digest. Its module documentation explicitly states that it does not connect to exchanges or produce live quotes. Quality diagnostics report missing fields, timestamp anomalies, sequence gaps, duplicate sequences, order-book snapshot anomalies and descriptive staleness; they do not repair or authenticate records.

The n8n monitor export was not discoverable through the current GitHub file search during this task. The existing monitor described in prior CI review was inactive and not imported/executed by CI. Re-open the exact export and inspect Code nodes and expressions before any runtime test.

## Architecture
1. **Provider adapters (read-only)** emit normalized events and explicit connection lifecycle events: connected, disconnected, heartbeat, reconnecting, snapshot-required and provider-error.
2. **Canonical envelope** carries event_id, instrument_id, event_type, provider, venue, event_time, received_at, status, sequence_number where supported, schema_version, payload_hash and raw-payload reference. Preserve provider-side sequence semantics and document whether gaps are meaningful.
3. **Event processor** validates schema, timestamps, identifiers, duplicates and sequence continuity. It never repairs missing events or infers aggressor side.
4. **Health state** is maintained per provider/venue/instrument/feed type. Suggested states: LIVE, DELAYED, HISTORICAL, SYNTHETIC, UNAVAILABLE, DEGRADED. LIVE requires a provider-confirmed live source, successful connection/heartbeat and freshness within the provider-specific contract.
5. **Event trigger** dispatches on feed lifecycle transitions, health state changes, sequence-gap detection and critical validation failures. Coalesce repeated identical faults; alert on state changes and sustained faults, not every tick.
6. **Five-minute reconciliation** queries last-seen event/heartbeat, event age, expected instrument coverage, sequence health, provider error count and alert delivery status. It repairs no market data; it only refreshes health conclusions and reports missing evidence.
7. **Terminal API** exposes provider, market group, instrument, feed type, health state, event age, last event time, last receive time, last successful heartbeat, reconnect count, recent error class, sequence gap count, coverage and status explanation.
8. **n8n workflow** receives a minimal health-change envelope from the backend and performs read-only formatting/notification. A separate scheduled trigger runs reconciliation every five minutes. Credentials remain in n8n credential storage; no secrets in Code nodes or exported JSON.

## Reliability and safety controls
- HTTP and provider calls use explicit timeout budgets and bounded retries with exponential backoff and jitter.
- Circuit state is per provider endpoint; open circuits suppress repeated calls and surface DEGRADED/UNAVAILABLE.
- Notifications are deduplicated using a stable alert key: provider + venue + instrument + feed type + fault class + state transition window. If any destination supports idempotency keys, use them. Durable alert deduplication must persist across executions; an in-memory Set only handles duplicates in a single run.
- A timeout after a notification write has uncertain outcome. Query delivery state before retrying when possible.
- Bound payload size, time window, pagination, batch size, and execution duration.
- Separate event ingestion credentials from any user/account credentials. The workflow must not access account or trading endpoints.
- Preserve source provenance and event timestamps. Never set LIVE based on the mere fact that a webhook arrived.
- Keep all schedules and webhooks inactive in shareable workflow JSON until the isolated test gate and explicit activation approval are satisfied.

## Proposed n8n topology
A. **Event notification workflow (inactive draft)**: Webhook Trigger -> Validate Envelope (Code) -> Classify Transition (Code) -> Deduplicate / Idempotency Lookup (durable store/API) -> Format Health Alert -> Notification destination (credential binding, optional).
B. **Five-minute reconciliation workflow (inactive draft)**: Schedule Trigger (5 minutes) -> Request backend health snapshot (read-only GET) -> Validate five market groups -> Compare prior health fingerprint (durable store/API) -> Emit only state changes and summary -> End.
C. **Failure path**: bounded retry -> circuit-state update in backend -> emit compact failure record -> no unbounded looping.

Do not implement the workflow until the exact target n8n version and supported node schemas are confirmed. Avoid community nodes unless necessary.

## Testing plan
### Unit and contract tests
- Valid state transition, duplicate event, malformed envelope, unknown status and unsupported feed type.
- Out-of-order event, duplicate event ID, duplicate sequence, sequence gap and provider-specific non-contiguous semantics.
- Stale event, future timestamp, invalid timezone, event/receive clock skew and missing heartbeat.
- Provider disconnect/reconnect, backoff limits, circuit open/half-open/closed transitions.
- Alert deduplication across separate executions and uncertain notification timeout behavior.
- Five-market coverage with a missing group, unexpected group, null/duplicate group, and mixed market statuses.
- Verify no user/account endpoint, order, route, wallet or trading capability is reachable from the workflow.

### Isolated n8n test gate
- Confirm exact n8n version and Code task runner configuration.
- Use disposable n8n user folder/database, no production credentials, and synthetic destination only.
- Structurally validate node IDs, connections, expressions, secrets, and `active: false`.
- Execute valid, invalid, duplicate, state-transition, reconnect, and cross-execution dedupe fixtures. Inspect node outputs and final run results; CLI exit code alone is insufficient.
- Do not import into or reset production n8n.

### End-to-end acceptance
- Feed lifecycle event -> backend state transition -> health API -> terminal panel.
- Five-minute reconciliation catches a deliberately omitted event notification.
- Duplicate alerts are suppressed durably, while new state transitions remain visible.
- CI evidence is tied to the exact branch and commit.
- Preview deployment is confirmed before any promotion.

## Rollout
1. Add read-only health-state schema and deterministic transition tests.
2. Wire provider adapter lifecycle and sequence/freshness diagnostics into health API.
3. Add terminal panel showing per-feed health and last-seen timestamps.
4. Add inactive n8n event and reconciliation workflow drafts after node compatibility audit.
5. Run isolated fixture tests; attach outputs and exact n8n version.
6. Deploy preview; verify end-to-end data path and alerts.
7. Only then consider activation, with explicit owner approval.

## Acceptance boundary
A workflow is considered operational only when the event path, reconciliation path, durable idempotency, health API, UI rendering, isolated runtime behavior and release evidence are all verified. A valid JSON file, structural checker, n8n health container, green partial CI, or dashboard mockup does not meet this bar.
