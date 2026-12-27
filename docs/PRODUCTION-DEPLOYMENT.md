# Private Docker deployment (Vercel-free)

This deployment packages the React frontend (TypeScript + esbuild) as static files served by Nginx and keeps FastAPI on the internal Compose network. It is intended for **local/private use only**. Optional deployment-wide bearer authentication is available; it is not a multi-user identity or per-user authorization system.

## Prerequisites

- Docker Engine with the Compose plugin.
- A host with enough disk space for images and the SQLite data volume.

## Build and start

From the repository root:

```bash
docker compose up --build -d
docker compose ps
```

Open http://127.0.0.1:8080. The frontend proxies `/api/` requests to the internal API service. The API has no host-published port. Compose waits for the API readiness health check before starting the frontend. Compose also starts `agent-supervisor`, a separate backend-image process that polls the shared SQLite queue and executes bounded batches.

Stop the stack:

```bash
docker compose down
```

The named `market_mind_data` volume persists SQLite data when containers are recreated. Do not run `docker compose down -v` unless you intentionally want to delete that volume.

## Persistent research-task supervisor

The `agent-supervisor` service shares the `market_mind_data` volume with the API. Queue submissions are committed to SQLite before returning; the supervisor polls every 2 seconds by default, recovers stale `running` tasks at startup after a 15-minute grace period, and dispatches up to 50 queued tasks per cycle with a maximum concurrency of 4. Tune with `AGENT_SUPERVISOR_POLL_SECONDS`, `AGENT_SUPERVISOR_BATCH_SIZE`, and `AGENT_SUPERVISOR_MAX_CONCURRENCY` in `docker-compose.yml`. The API no longer schedules queued work in its own process. Atomic SQLite claims and execution-token fencing prevent duplicate workers from finalizing the same attempt. This is durable single-host queueing on the shared SQLite volume, not a distributed broker or multi-host queue. The API status endpoint reports supervisor heartbeat state; the dedicated
`agent-supervisor` Compose service now also carries an active healthcheck
(`python -m app.analytical_agent_tasks --health`, checking heartbeat freshness,
PID liveness and SQLite quick_check), optional `backend/.env` provider settings,
a 30s graceful-stop window, bounded JSON log rotation and secret-redacting
structured logs. `bash scripts/deploy_check.sh` verifies the heartbeat health
in addition to process state. The optional daily research cycle runs in a
bounded daemon thread after dispatch so external provider or Zulip latency
cannot stall heartbeats, and is disabled in Compose by default
(`MARKET_MIND_DAILY_CYCLE_ENABLED=false`). The backend image bundles the
allowlisted `.agents/skills` playbooks so specialist agents can actually load
and use them in-container. Check `docker compose ps` and local
`docker compose logs agent-supervisor` for diagnostics; never share raw logs.

## Optional n8n workflow review and import service

The Compose file includes an **opt-in** n8n service pinned to n8n 2.47.7. It is not started by the default stack. The editor is published only on host loopback at `http://127.0.0.1:5678`; its SQLite database and encryption key persist in the separate `n8n_data` volume. The HTTP editor is for local development only—do not expose port 5678 to a LAN or the public internet.

Start the normal stack and the optional n8n service:

```bash
docker compose --profile n8n up --build -d
docker compose ps
```

Open `http://127.0.0.1:5678` and complete n8n's owner-account setup. In n8n, create an API key with only the workflow create/read permissions required by the importer. Keep the key private.

To enable the separate Market Mind importer, provide these values through the backend deployment's uncommitted `.env` file or secret manager:

```env
N8N_BASE_URL=http://n8n:5678
N8N_API_KEY=replace-with-the-n8n-api-key
N8N_REVIEWER_TOKENS_JSON={"reviewer-1":{"token":"replace-with-a-long-random-reviewer-token","roles":["reviewer"]},"importer-1":{"token":"replace-with-a-different-long-random-importer-token","roles":["importer"]}}
```

Use different high-entropy tokens for the reviewer and importer. Never commit these values, place them in frontend variables, or share them in chat. Restart the backend after setting them:

```bash
docker compose up -d --force-recreate backend
```

The workflow path is: generate/submit draft → authenticated human review → explicit importer request. The importer revalidates the approved draft and creates it in n8n inactive, then reads it back to verify `active:false`. It never activates or executes a workflow. Only the restricted manual-trigger and Set nodes are accepted. An uncertain create result is recorded and blocks retries; inspect n8n manually before any further action.

Check n8n health and logs:

```bash
curl --fail http://127.0.0.1:5678/healthz
docker compose logs --tail=100 n8n backend
```

Stop the optional service with `docker compose --profile n8n stop n8n`. Its data remains in `n8n_data`; do not use `docker compose down -v` unless you intend to delete all named volumes. This local Compose setup is a development integration, not a hardened public deployment.

## Security boundary

The frontend listener is bound to loopback (127.0.0.1), not all network interfaces. Compose drops Linux capabilities and enables `no-new-privileges`.

For an additional deployment-wide API bearer gate, set these values in the backend's uncommitted environment file or secret manager:

```env
API_AUTH_REQUIRED=true
API_AUTH_TOKEN=replace-with-a-random-secret-at-least-32-characters-long
```

Generate a unique high-entropy token locally (for example with `openssl rand -hex 32`); do not reuse the n8n reviewer/importer tokens. Keep it server-side and never commit it or place it in frontend variables. Restart the backend after changing the environment. When enabled, all API routes except the minimal `/api/health` and `/api/ready` probes require `Authorization: Bearer <token>`; CORS preflight requests are allowed. If the required token is missing or shorter than 32 characters, protected requests fail closed with HTTP 503. Local development remains unauthenticated by default (`API_AUTH_REQUIRED=false`).

This is a shared deployment token, not individual user accounts, session management, or per-user role-based authorization. The n8n review/import routes retain their separate reviewer/importer role checks. Do not publish the service directly to the public internet: use a separately maintained TLS reverse proxy, restrict administrative access, apply request limits, and obtain an independent security review before remote exposure. The app remains a single-user research workspace.

No provider credentials are required. The built-in market-data adapter is synthetic-only; this deployment does not create live market connectivity. Brokerage execution and order routing remain disabled.

## Host deployment verification

After deploying to a Docker host, run the read-only verification script from the repository root:

```bash
bash scripts/deploy_check.sh
```

If the optional n8n profile is enabled, include its health, loopback binding, and backend-to-n8n network checks:

```bash
bash scripts/deploy_check.sh --with-n8n
```

To explicitly ask the script to build and start the stack before checking it:

```bash
bash scripts/deploy_check.sh --start
# or, including optional n8n
bash scripts/deploy_check.sh --start --with-n8n
```

The script checks Compose configuration, API readiness, frontend response, absence of a host-published backend port, loopback-only frontend/n8n bindings, the agent-supervisor process, and SQLite PRAGMA integrity_check against the persistent application database. It prints PASS/FAIL summaries only; it does not dump environment variables or service logs. It does not configure reviewer credentials, prove that an n8n API key is valid, or import a workflow. Keep those as separate controlled acceptance tests. A successful CI run validates the GitHub-hosted runner only; run this script on the actual target host to record host-specific evidence.

## Repository security scanning

GitHub Actions runs the open-source Trivy filesystem scanner against the repository for high/critical dependency vulnerabilities and exposed secrets. The existing dependency audit remains in place. Review findings before deployment; do not put credentials into the repository or CI output.

## Supervisor heartbeat and health
The `GET /api/analytical-agent-supervisor/status` response includes a persisted supervisor heartbeat when the dedicated supervisor process has started. It reports the process ID, instance identifier, last heartbeat time and age, polling configuration, and one of these health states: `starting`, `healthy`, `stale`, `failed`, `stopped`, or `not_started`. The stale threshold is the greater of 15 seconds or three poll intervals plus five seconds.

The heartbeat is operational telemetry, not a distributed leader-election or process-liveness guarantee. A stale heartbeat indicates that the API has not observed a recent update; confirm the actual container/process state in the deployment runtime. The task queue remains single-host SQLite.

## Read-only API load probe

After the stack is healthy, run a bounded GET-only load probe against readiness:

```bash
python scripts/load_check.py --url http://127.0.0.1:8080/api/ready --requests 120 --concurrency 8
```

The probe reports request throughput, p50/p95/max latency, HTTP status counts, and error rate. It does not log response bodies, headers, environment values, or credentials. Optional `--max-p95-ms` and `--max-error-rate` arguments add explicit acceptance thresholds. Start with modest request counts and concurrency; this is a smoke/load diagnostic, not a capacity certification or a substitute for a representative workload test.

## Routine operations

```bash
# Container state and health
docker compose ps

# Recent service logs
docker compose logs --tail=200 backend agent-supervisor frontend

# Current container resource use
docker stats --no-stream

# Confirm loopback-only published web listener
docker compose port frontend 8080

# API readiness through the frontend proxy
curl --fail http://127.0.0.1:8080/api/ready
```

The expected published web address is `127.0.0.1:8080`; the API should have no host-published port. A successful health check does not establish data freshness, provider licensing, backup recoverability, or public-deployment security.

## Supervisor restart and task-recovery drill

The research-task queue is persisted in the shared SQLite volume. To verify process-restart recovery on a disposable or maintenance deployment:

1. Confirm a recent database backup exists.
2. Submit a non-sensitive test research task and record its task ID.
3. Stop the supervisor while no task is being processed:

   ```bash
   docker compose stop agent-supervisor
   ```

4. If testing interrupted-task recovery specifically, use a controlled test fixture to mark a test task as stale-running; do not modify a production task row manually.
5. Start the supervisor again:

   ```bash
   docker compose start agent-supervisor
   docker compose ps agent-supervisor
   ```

6. Check the task status and audit events through the authenticated application API. A stale `running` task is eligible for requeue after the configured 15-minute grace period. Recovery requeues; it does not itself execute a task. The supervisor then dispatches queued tasks according to its bounded polling configuration.

Automated tests include a two-process SQLite restart simulation, stale-task recovery, recent-running-task preservation, concurrent recovery, and execution-token fencing. Those tests establish application behavior against a local test database; they do not replace a host-specific volume-loss, backup-restore, or power-failure drill.

## SQLite backup and restore

Create a backup directory before starting:

```bash
mkdir -p backups
```

Create a verified online SQLite backup:

```bash
docker compose exec -T backend python backup_database.py /backups/market_mind-$(date -u +%Y%m%dT%H%M%SZ).db --source /data/market_mind.db
```

**Note:** the current simple Compose file does not mount a host backup directory. For backups, either add a reviewed bind mount to the backend service (e.g. `./backups:/backups`) before running the command, or copy the backup out of the container with `docker cp`. Keep backups encrypted and access-controlled; never commit database files to Git.

Restore only after stopping the stack and preserving a separate copy of the current database. The restore command refuses to overwrite an existing target unless `--overwrite` is supplied:

```bash
docker compose stop
docker compose run --rm --no-deps --entrypoint python backend restore_database.py /backups/market_mind-YYYYMMDDTHHMMSSZ.db /data/market_mind.db --overwrite
docker compose up -d
```

Replace the example timestamp with the actual backup filename. Test restores against a disposable volume before relying on this procedure.

### Volume drill and preflight (added 2026-11-24)

`scripts/docker_volume_drill.py` automates the disposable-volume procedure above
without ever stopping the running stack:

```bash
python3 scripts/docker_volume_drill.py plan --source-volume market_mind_data --backup-dir ./backups
python3 scripts/docker_volume_drill.py backup --apply --image <backend-image> --source-volume market_mind_data --backup-dir ./backups
python3 scripts/docker_volume_drill.py restore --apply --image <backend-image> \
  --source-volume market_mind_data --target-volume market_mind_data-drill \
  --backup ./backups/market_mind-YYYYMMDDTHHMMSSZ.db --backup-dir ./backups
```

`plan` is the default and invokes no Docker binary. `backup`/`restore` require
`--apply`; restore refuses the source volume and any existing target, verifies
the backup checksum, compares the backup fingerprint with an in-container
fingerprint of the restored volume (using the shared `dr_common` algorithm), and
only then removes the throwaway target. Success is
`status=restored_and_verified`, `comparison=matched`. The script never runs
`docker compose down -v`. Its tests use a fake Docker shim and do **not** prove
a real volume restore. Run the drill on an authorized Docker host before use.

Validate DR variables without printing values:

```bash
python3 -c "import sys; sys.path.insert(0,'scripts'); import dr_common, json; print(json.dumps(dr_common.validate_dr_environment()))"
```

`GET /api/backup/status` now reports `freshness` (`never_run`/`ok`/`stale`) and
`newest_age_seconds`. Configure `MARKET_MIND_BACKUP_MAX_AGE_SECONDS` (default
90000) and alert on `stale`; this is monitoring only and never gates `/api/ready`.

## Release gates

This packaging is not a public production release. Before any public deployment, implement and independently review authentication/authorization, TLS and ingress controls, migration/rollback procedures, observability, and a licensed market-data provider integration. Verify provider entitlements, symbol mapping, rate limits, timestamps, and stale-data handling before enabling any real feed. Automate backup retention and conduct a host-specific recovery drill.
