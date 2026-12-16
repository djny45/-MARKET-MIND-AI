import os
import secrets
import threading
import time
from typing import Annotated

import docker
from docker.errors import DockerException, ImageNotFound
from fastapi import Depends, FastAPI, Header, HTTPException
from pydantic import BaseModel, Field

app = FastAPI(title="MARKET-MIND-AI Python Runner", docs_url=None, redoc_url=None)
client = docker.from_env()
RUNNER_TOKEN = os.environ.get("PYTHON_RUNNER_TOKEN", "")
IMAGE = os.environ.get("PYTHON_RUNNER_IMAGE", "python:3.12-slim")
MAX_SOURCE_BYTES = 20 * 1024
MAX_RUNTIME_SECONDS = 5
MAX_OUTPUT_BYTES = 16 * 1024
MAX_CONCURRENT_RUNS = 2
RUN_SLOTS = threading.BoundedSemaphore(MAX_CONCURRENT_RUNS)


class ExecuteRequest(BaseModel):
    code: str = Field(min_length=1, max_length=20_480)


def require_token(authorization: Annotated[str | None, Header()] = None):
    supplied = authorization or ""
    expected = f"Bearer {RUNNER_TOKEN}" if RUNNER_TOKEN else ""
    if not RUNNER_TOKEN or len(RUNNER_TOKEN) < 32 or not secrets.compare_digest(supplied, expected):
        raise HTTPException(status_code=401, detail="Unauthorized")


@app.get("/health")
def health():
    return {
        "status": "ok" if len(RUNNER_TOKEN) >= 32 else "misconfigured",
        "runtime": "docker-isolated",
        "network": "disabled",
        "capacity": MAX_CONCURRENT_RUNS,
    }


@app.post("/v1/execute", dependencies=[Depends(require_token)])
def execute(payload: ExecuteRequest):
    source = payload.code
    if len(source.encode("utf-8")) > MAX_SOURCE_BYTES:
        raise HTTPException(status_code=413, detail="Source exceeds 20 KB.")
    if not RUN_SLOTS.acquire(blocking=False):
        raise HTTPException(status_code=429, detail="Python runner is at capacity. Retry shortly.")

    started = time.monotonic()
    container = None
    try:
        container = client.containers.run(
            IMAGE,
            command=["python", "-I", "-c", source],
            detach=True,
            init=True,
            tty=True,
            network_disabled=True,
            read_only=True,
            user="65534:65534",
            cap_drop=["ALL"],
            security_opt=["no-new-privileges:true"],
            mem_limit="128m",
            memswap_limit="128m",
            nano_cpus=500_000_000,
            pids_limit=32,
            tmpfs={"/tmp": "rw,noexec,nosuid,nodev,size=8m"},
            working_dir="/tmp",
            environment={"PYTHONDONTWRITEBYTECODE": "1", "PYTHONUNBUFFERED": "1"},
            labels={"app": "market-mind-ai-python-runner", "purpose": "ephemeral-user-code"},
        )
        try:
            wait_result = container.wait(timeout=MAX_RUNTIME_SECONDS)
        except Exception as error:
            # A timeout kills only this disposable container. Other Docker/API
            # failures are reported as service errors, not mislabeled timeouts.
            container.kill()
            if error.__class__.__name__ not in {"ReadTimeout", "Timeout", "APIError"}:
                raise
            return {
                "ok": False,
                "error": "Execution exceeded the 5-second time limit.",
                "exitCode": None,
                "durationMs": round((time.monotonic() - started) * 1000),
            }

        # Stream logs and stop retaining bytes after the fixed output cap. TTY
        # mode intentionally merges stderr/stdout into a single bounded console.
        chunks = []
        output_size = 0
        truncated = False
        for chunk in container.logs(stdout=True, stderr=True, stream=True, follow=False):
            remaining = MAX_OUTPUT_BYTES - output_size
            if remaining <= 0:
                truncated = True
                break
            part = chunk[:remaining]
            chunks.append(part)
            output_size += len(part)
            if len(chunk) > remaining:
                truncated = True
                break
        output = b"".join(chunks).decode("utf-8", errors="replace")
        exit_code = wait_result.get("StatusCode", 1)
        return {
            "ok": exit_code == 0,
            "stdout": output if exit_code == 0 else "",
            "stderr": output if exit_code != 0 else "",
            "exitCode": exit_code,
            "durationMs": round((time.monotonic() - started) * 1000),
            "truncated": truncated,
        }
    except ImageNotFound:
        raise HTTPException(status_code=503, detail="Python runtime image is not installed on the runner host.")
    except DockerException:
        raise HTTPException(status_code=503, detail="Isolated container runtime is unavailable.")
    finally:
        if container is not None:
            try:
                container.remove(force=True)
            except DockerException:
                pass
        RUN_SLOTS.release()
