# Isolated Python Runner

This service is intentionally separate from the Next.js web process. It requires a Docker-capable host and a private network connection from the web application.

## Environment

- `PYTHON_RUNNER_TOKEN`: long random secret shared only with the Next.js server.
- `PYTHON_RUNNER_IMAGE`: optional pre-pulled Python image (default `python:3.12-slim`).

## Run

Install requirements, ensure the host has Docker Engine and pull the runtime image:

```bash
docker pull python:3.12-slim
pip install -r requirements.txt
PYTHON_RUNNER_TOKEN='replace-with-a-long-random-secret' uvicorn app.main:app --host 127.0.0.1 --port 8080
```

Do not expose port 8080 to the public internet. Put it on a private network reachable by the Next.js server only. Configure `PYTHON_RUNNER_URL` and `PYTHON_RUNNER_TOKEN` in the Next.js server environment.

## Isolation controls

Each run uses a disposable container with networking disabled, read-only root filesystem, non-root UID, all Linux capabilities dropped, no-new-privileges, 128 MiB memory/swap ceiling, 0.5 CPU, 32 PID ceiling, 8 MiB temporary filesystem, 5-second runtime limit and 16 KiB combined output cap. The container is force-removed after execution.

This first version deliberately has no pip/package installation, persistent workspace, file upload, notebook kernel, or host filesystem mount. Add those only through a separate allowlisted, audited design. Docker isolation is defense-in-depth, not a substitute for a hardened dedicated runner host, seccomp/AppArmor policy, egress controls and host patching. Do not run this service on the same host with access to application secrets or production databases.
