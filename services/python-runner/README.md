# Isolated Python Runner — Disabled Preview Component

This service is a separately isolated component retained for architecture and test coverage. **It is not deployed or connected to the public learning preview. Python script execution is disabled.** The preview editor is for writing and reading Python examples; it does not submit source code to this service.

## Current status

- Runner service: source code and unit tests only; not deployed.
- Web execution route: fail-closed unless the server-side feature flag is explicitly enabled.
- Preview UI: execution control disabled; no code-submission request is made.
- Credentials: no runner token or runner URL is configured in the preview.
- Network access from per-job containers: disabled.
- No package installation, persistent workspace, file upload, notebook kernel, or host filesystem mount.

Do not enable this service or expose its API as part of the public preview. Any future decision to operate a code execution service requires a separate security review, authenticated access design, edge rate limiting, dedicated hardened host, and explicit approval. An Origin check is only a CSRF defence; it is not authentication. Docker socket access is effectively privileged on the host, so the service must never share a host with production secrets, databases, or unrelated workloads.

## Container design

The runner image uses a multi-stage Alpine build. The final runtime image removes unused pip executables and package metadata; application dependencies are copied from the builder. The service process runs as a non-root user.

Each requested job, if the service is ever separately reviewed and operated, is designed around a disposable container with networking disabled, a read-only root filesystem, non-root UID, dropped Linux capabilities, no-new-privileges, bounded CPU/memory/PIDs, a small temporary filesystem, a hard runtime limit, bounded output, limited concurrency, and forced cleanup.

These controls are defense-in-depth, not a guarantee of safety. Host hardening, patching, seccomp/AppArmor policy and strict isolation remain necessary.

## Tests

Run unit tests in a development environment only:

```bash
pip install -r requirements-dev.txt
PYTHONPATH=. pytest -q
```

These tests validate runner behavior; passing tests do not mean the service is deployed or enabled.
