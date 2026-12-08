"""Server-side credential presence for optional external integrations.

This module never reads, logs or serializes a secret *value*. It reports only
whether an expected environment variable is non-empty, so a landing page can
show a masked status badge without ever receiving a credential.

Presence is not authorization: ``connection_verified`` stays false until a
real, documented provider exchange is implemented and attested. Nothing here
claims live data or executes orders.
"""
from __future__ import annotations

import os
from dataclasses import asdict, dataclass
from typing import Any

from fastapi import APIRouter


@dataclass(frozen=True)
class IntegrationCredential:
    name: str
    label: str
    env_vars: tuple[str, ...]
    purpose: str
    boundary: str

    def to_payload(self, configured: bool) -> dict[str, Any]:
        return {
            **asdict(self),
            "env_vars": list(self.env_vars),
            "credential_configured": configured,
            "status": "configured" if configured else "not_configured",
            "connection_verified": False,
        }


EXTERNAL_INTEGRATIONS: tuple[IntegrationCredential, ...] = (
    IntegrationCredential(
        name="exocharts",
        label="Exocharts",
        env_vars=("EXOCHART_API_KEY", "EXOCHARTS_API_KEY"),
        purpose="Optional reference to an Exocharts orderflow research workspace.",
        boundary=(
            "Official Exocharts help pages document exchange/data-account "
            "connections inside Desktop Pro, not a public Exocharts server "
            "market-data API. The EULA prohibits reverse engineering. This "
            "flag records credential presence only; no Exocharts endpoint is "
            "called and no live claim is made."
        ),
    ),
    IntegrationCredential(
        name="marketlab",
        label="Market Lab",
        env_vars=("MARKETLAB_API_KEY", "MARKET_LAB_API_KEY", "MARKETLAB_MMT_API_KEY"),
        purpose="Optional Market Lab / MMT market-data access for research.",
        boundary=(
            "Standalone Binance, BULK and Hyperliquid data needs no credential. "
            "An MMT key is provider-side and stays on the backend; presence does "
            "not prove entitlement or connectivity."
        ),
    ),
)


def integration_status() -> dict[str, Any]:
    """Masked credential status for optional integrations. No network I/O."""
    integrations = []
    for credential in EXTERNAL_INTEGRATIONS:
        configured = any(
            os.environ.get(name, "").strip() for name in credential.env_vars
        )
        integrations.append(credential.to_payload(configured))
    return {
        "status": "ok",
        "mode": "credential_presence_only",
        "integrations": integrations,
        "configured_count": sum(
            1 for item in integrations if item["credential_configured"]
        ),
        "count": len(integrations),
        "secret_values_exposed": False,
        "note": (
            "A configured flag means an environment variable is non-empty on "
            "the backend. It is not an entitlement, a verified connection, a "
            "live price or a trading capability. Secret values are never "
            "returned or logged."
        ),
    }


router = APIRouter()


@router.get("/api/integrations/status")
def external_integration_status() -> dict[str, Any]:
    """Masked credential presence. No secret value or provider call."""
    return integration_status()
