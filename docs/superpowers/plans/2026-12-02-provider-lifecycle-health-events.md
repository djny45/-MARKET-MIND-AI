# Provider Lifecycle Health Events Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add a deterministic, read-only provider lifecycle state model that emits explicit health-transition records without claiming live connectivity.

**Architecture:** Extend the existing `ProviderHealthRegistry` rather than introducing a parallel health subsystem. Lifecycle observations (connected, disconnected, heartbeat, reconnecting, provider-error) update per-provider state and produce transition records only when the externally visible health state changes. This first slice remains process-local; persistence, adapter wiring, reconciliation scheduling, n8n delivery and terminal rendering remain separate follow-up tasks.

**Tech Stack:** Python 3.11+, dataclasses, existing `ProviderHealthRegistry`, unittest/pytest conventions already used in `backend/tests/test_provider_health.py`.

**Spec:** `docs/superpowers/specs/2026-12-02-event-driven-market-health-monitor-design.md`

## Global Constraints

- No provider network calls are added.
- No provider is marked LIVE solely because a lifecycle event or webhook arrived.
- Existing freshness and licensing gates remain authoritative.
- Health states remain descriptive and research-only.
- No broker execution, order routing, wallet signing, account endpoints or trading actions.
- No production n8n workflow is activated.

## Review Focus

- A heartbeat from an unregistered provider must not silently authenticate a source or create a LIVE claim.
- Repeated identical lifecycle events must not create duplicate state-transition records.
- Disconnect after a healthy observation must degrade health immediately.
- Reconnect must not erase prior error history or imply market data has resumed.
- Out-of-order lifecycle timestamps must not move the recorded last-event time backwards.

---

### Task 1: Deterministic provider lifecycle transitions

**Files:**
- Modify: `backend/app/provider_health.py`
- Test: `backend/tests/test_provider_health.py`

**Interfaces:**
- Consumes: Existing `ProviderHealthRegistry`, `ProviderObservation`, `DataStatus`.
- Produces: A typed lifecycle observation method and a read-only transition history in the registry report. Lifecycle event types are limited to `connected`, `disconnected`, `heartbeat`, `reconnecting`, and `provider_error`. Transition records retain provider, event type, event timestamp, previous health and resulting health.

- [ ] **Step 1: Write failing tests** for disconnect degrading a previously healthy provider, duplicate lifecycle event suppression, heartbeat not creating a LIVE attestation, and out-of-order timestamps not moving last-event time backwards.
- [ ] **Step 2: Run the focused provider-health tests** and confirm each new assertion fails for the intended missing behavior.
- [ ] **Step 3: Implement the minimal lifecycle state and transition logic** in `provider_health.py`; do not add network adapters, background threads, timers, or persistence in this slice.
- [ ] **Step 4: Run focused tests, then the complete backend test suite**; report any pre-existing failures by name.
- [ ] **Step 5: Review the diff** for accidental changes to licensing, freshness thresholds, source attestation or research-only boundaries.
- [ ] **Step 6: Commit** with message `feat: model provider lifecycle health transitions`.

## Explicitly deferred

- Durable SQLite transition/event storage and cross-process reconciliation.
- Actual provider WebSocket/HTTP lifecycle adapters.
- Five-minute scheduled reconciliation.
- n8n webhook delivery and isolated runtime testing.
- Health API and terminal UI integration.
- Any claim that market quotes or order-flow events are live.
