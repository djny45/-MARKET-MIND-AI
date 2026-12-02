# Provider health lifecycle — next implementation plan

## Current verified state

- Existing PR #139 adds lifecycle state to the in-memory `ProviderHealthRegistry`.
- The feature is not durable: provider lifecycle state, event-ID deduplication and transition history are held in process memory.
- The current market-data SQLite store uses schema version 1. `docs/DEVELOPMENT.md` explicitly requires tested forward migrations for future schema changes.
- Existing `GET /api/providers/status` and provider-health UI exist; the lifecycle transition report is not yet persisted or connected to the API/UI.
- The design requires event-driven detection plus a five-minute reconciliation pass, preserving event time and receive time.
- The data environment currently has no live or delayed provider configured. No live status may be inferred from a heartbeat or lifecycle event.

## Scope

Add a durable, append-only provider-lifecycle observation store using the existing single-host SQLite database. Keep provider status attribution and lifecycle state separate. Expose read-only lifecycle summary through the existing provider-status API and existing provider-health panel.

## Architecture and proposed schema

Create a versioned forward migration (schema version 2) using the repository's tested SQLite migration conventions. Do not silently alter baseline version 1.

Proposed append-only table:
- `provider_lifecycle_events`
- `id INTEGER PRIMARY KEY AUTOINCREMENT`
- `provider TEXT NOT NULL`
- `event_id TEXT NOT NULL`
- `event_type TEXT NOT NULL CHECK (...)` restricted to connected, disconnected, heartbeat, reconnecting, provider_error
- `event_at TEXT NOT NULL` (provider event time, timezone-aware ISO-8601)
- `received_at TEXT NOT NULL` (local UTC receive time)
- `payload_digest TEXT` (optional digest of canonical, bounded metadata only; never store credentials/raw secrets)
- `UNIQUE(provider, event_id)`
- index on `(provider, event_at DESC)`

The storage layer must:
1. Validate provider identifiers, event types, timezone-aware timestamps and non-empty stable IDs.
2. Insert idempotently under the unique key. Duplicate deliveries must not create duplicate transition rows.
3. Preserve original event time and local receive time separately.
4. Return bounded, ordered read-only summaries; do not expose arbitrary raw payload.
5. Handle older events without moving the latest state backwards. Keep event history, while latest state is derived using event time plus deterministic tie-break.
6. Use explicit transactions and existing SQLite tuning/connection code.
7. Keep one-host SQLite coordination assumption; do not imply multi-host guarantees.

## API and UI integration

- Extend the existing authenticated `GET /api/providers/status` response with a bounded lifecycle summary (last event time, receive time, lifecycle state, recent transition count).
- Do not change live-provider attestation logic, licensing gates, freshness rules or existing status values.
- Ensure a heartbeat/connected event never changes data status to LIVE.
- Connect the existing provider-health panel only to returned server fields. Clearly show lifecycle evidence separately from data freshness/status, including unavailable/unknown and no-events states.
- Keep all endpoints read-only to the UI; lifecycle writes must only come from trusted backend adapter integration, not arbitrary browser input.

## Reconciliation

Implement an idempotent, bounded five-minute reconciliation service only after durable storage and API contract tests pass. It should compare last-received lifecycle evidence and existing market-data freshness observations, surface stale/missing evidence, and never repair or invent market events.

Do not add a production schedule or activate n8n during the first storage/API slice.

## Required tests

- Migration from empty DB and existing schema v1 to v2.
- Idempotent re-run and rejection of a database with a newer schema version.
- Duplicate event ID across repeated calls and separate connections.
- Two-process insertion race on the single-host SQLite file.
- Event timestamp versus receive timestamp preservation.
- Out-of-order events and deterministic latest-state selection.
- Invalid event type, empty event ID, malformed provider and naive timestamp rejection.
- Bounded report ordering and size.
- API auth and read-only response contract.
- Heartbeat and connected events cannot create LIVE data status or bypass license attestation.
- Existing backup/restore and migration recovery regression suite remains green.

## Explicit non-goals

- No exchange or broker credentials, account endpoints, order placement, routing, wallet signing or trade execution.
- No claims of live prices or live providers; no data source currently configured proves this.
- No production n8n import or activation.
- No multi-host SQLite guarantees.
- No UI mock data presented as real health.
- No public deployment or Vercel promotion until preview and release evidence exist.

## Acceptance gate

The feature is considered integrated only when the migration, unit tests, two-process idempotency test, API/UI contract, complete backend/frontend/browser/Compose/security CI and exact-commit verification all pass.
