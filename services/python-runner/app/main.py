import os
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


class ExecuteRequest(BaseModel):
    code: str = Field(min_length=1, max_length=20_480)


def require_token(authorization: Annotated[str | None, Header()] = None):
    if not RUNNER_TOKEN or authorization != f"Bearer {RUNNER_TOKEN}":
        raise HTTPException(status_code=401, detail="Unauthorized")


@app.get("/health")
def health():
    return {"status": "ok", "runtime": "docker-isolated", "network": "disabled"}


@app.post("/v1/execute", dependencies=[Depends(require_token)])
def execute(payload: ExecuteRequest):
    source = payload.code
    if len(source.encode("utf-8")) > MAX_SOURCE_BYTES:
        raise HTTPException(status_code=413, detail="Source exceeds 20 KB.")

    started = time.monotonic()
    container = None
    try:
        container = client.containers.run(
            IMAGE,
            command=["python", "-I", "-c", source],
            detach=True,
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
        except Exception:
            container.kill()
            return {
                "ok": False,
                "error": "Execution exceeded the 5-second time limit.",
                "exitCode": None,
                "durationMs": round((time.monotonic() - started) * 1000),
            }

        logs = container.logs(stdout=True, stderr=True)
        output = logs[:MAX_OUTPUT_BYTES].decode("utf-8", errors="replace")
        exit_code = wait_result.get("StatusCode", 1)
        return {
            "ok": exit_code == 0,
            "stdout": output if exit_code == 0 else "",
            "stderr": output if exit_code != 0 else "",
            "exitCode": exit_code,
            "durationMs": round((time.monotonic() - started) * 1000),
            "truncated": len(logs) > MAX_OUTPUT_BYTES,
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
