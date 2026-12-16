# Isolated Python Runner

This service is intentionally separate from the Next.js web process. It requires a Docker-capable, dedicated runner host and private network access from the web application.

## Environment

- `PYTHON_RUNNER_TOKEN`: random secret of at least 32 characters, shared only with the Next.js server.
- `PYTHON_RUNNER_IMAGE`: optional pre-pulled Python image (default `python:3.12-slim`).

## Run

Build and start the runner on a dedicated, hardened Docker host. The service container runs as a non-root user. It needs access to the Docker socket to create short-lived child containers, so this service is effectively privileged with respect to that host: do not colocate production secrets, databases or unrelated workloads on it.

```bash
docker pull python:3.12-slim
docker build -t market-mind-python-runner:local .
export PYTHON_RUNNER_TOKEN="$(python -c 'import secrets; print(secrets.token_urlsafe(48))')"
DOCKER_GID="$(stat -c '%g' /var/run/docker.sock)"
docker run -d --name market-mind-python-runner \
  --restart unless-stopped \
  --read-only \
  --tmpfs /tmp:rw,noexec,nosuid,nodev,size=16m \
  --mount type=bind,src=/var/run/docker.sock,dst=/var/run/docker.sock \
  --group-add "$DOCKER_GID" \
  -p 127.0.0.1:8080:8080 \
  -e PYTHON_RUNNER_TOKEN \
  market-mind-python-runner:local
```

Keep port 8080 private. For a remote Next.js deployment, place a private HTTPS gateway or service mesh between Vercel and the runner; do not expose the Docker runner directly to the internet. Configure these variables in the Next.js server environment:

- `PYTHON_RUNNER_ENABLED=true` — explicit operator opt-in, only after access control is active.
- `PYTHON_RUNNER_URL` — private HTTPS runner URL (loopback is allowed only for local development).
- `PYTHON_RUNNER_TOKEN` — same secret as the runner.
- `PYTHON_RUNNER_ALLOWED_ORIGIN` — exact origin of the protected terminal, e.g. `https://terminal.example.com`.

**Do not enable execution on an unauthenticated public terminal.** Put the terminal behind an authenticated private-access boundary (such as Vercel SSO or an equivalent identity-aware proxy) and configure edge rate limits before enabling the runner. The Origin check is a browser CSRF defence, not authentication; non-browser clients can forge Origin headers. The runner endpoint itself must remain private.

## Isolation controls

Each run uses a disposable container with networking disabled, read-only root filesystem, non-root UID, all Linux capabilities dropped, no-new-privileges, 128 MiB memory/swap ceiling, 0.5 CPU, 32 PID ceiling, 8 MiB temporary filesystem, 5-second runtime limit and 16 KiB output cap. At most two jobs run concurrently. The container is force-removed after execution.

This first version deliberately has no pip/package installation, persistent workspace, file upload, notebook kernel, or host filesystem mount. Add those only through a separate allowlisted, audited design. Docker isolation is defense-in-depth, not a substitute for a hardened dedicated runner host, seccomp/AppArmor policy, egress controls and host patching. Do not run this service on a host with access to application secrets or production databases.

## Tests

```bash
pip install -r requirements-dev.txt
PYTHONPATH=. pytest -q
```
