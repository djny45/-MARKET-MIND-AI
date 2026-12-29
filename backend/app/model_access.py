"""Explicit model provider and tier assignments for the 550 logical research agents.

Supported providers are mercury (Inception Labs cloud) and ollama
(self-hosted Ollama). The operator must select MARKET_MIND_MODEL_PROVIDER
and a model explicitly; this module never silently defaults to a provider or
model and never falls back between providers.
"""
from __future__ import annotations

import os

SENIOR_AGENT_IDS = frozenset(f"worker_{index:03d}" for index in range(1, 21))
AGENT_COUNT = 550
CLOUD_PROVIDER = "mercury"
OLLAMA_PROVIDER = "ollama"
SUPPORTED_PROVIDERS = frozenset({CLOUD_PROVIDER, OLLAMA_PROVIDER})


class ModelAccessConfigurationError(ValueError):
    """Raised when MARKET_MIND_MODEL_PROVIDER is set to an unsupported value."""


def _selected_provider(env) -> str:
    return str(env.get("MARKET_MIND_MODEL_PROVIDER", "")).strip().lower()


def model_assignment(agent_id: str, environ=None) -> dict:
    """Resolve an agent's tier and explicitly configured provider/model."""
    env = os.environ if environ is None else environ
    if not isinstance(agent_id, str) or not agent_id.startswith("worker_"):
        raise ValueError("agent_id must identify a registered worker")
    try:
        index = int(agent_id.removeprefix("worker_"))
    except ValueError as exc:
        raise ValueError("agent_id must identify a registered worker") from exc
    if index < 1 or index > AGENT_COUNT or agent_id != f"worker_{index:03d}":
        raise ValueError("agent_id must identify a registered worker")

    tier = "premium" if agent_id in SENIOR_AGENT_IDS else "standard"
    provider = _selected_provider(env)
    enabled = str(env.get("INTELLIGENCE_CORE_ENABLED", "false")).strip().lower() == "true"

    if not provider:
        return {
            "agent_id": agent_id,
            "tier": tier,
            "provider": "none",
            "model": None,
            "configured": False,
            "credential_configured": False,
            "endpoint_configured": False,
            "tier_env": None,
            "reason": "provider_not_configured",
            "inference_enabled": False,
            "note": (
                "No MARKET_MIND_MODEL_PROVIDER is configured; set 'ollama' or "
                "'mercury' and an explicit model."
            ),
        }

    if provider not in SUPPORTED_PROVIDERS:
        raise ModelAccessConfigurationError(
            f"Unsupported MARKET_MIND_MODEL_PROVIDER '{provider}'; "
            "supported providers are 'mercury' and 'ollama'."
        )

    if provider == OLLAMA_PROVIDER:
        base_url = str(env.get("OLLAMA_BASE_URL", "")).strip()
        model = str(env.get("OLLAMA_MODEL", "")).strip()
        configured = bool(enabled and base_url and model)
        return {
            "agent_id": agent_id,
            "tier": tier,
            "provider": OLLAMA_PROVIDER,
            "model": model or None,
            "configured": configured,
            "credential_configured": False,
            "endpoint_configured": bool(base_url),
            "tier_env": "OLLAMA_MODEL",
            "reason": None if configured else "provider_not_configured",
            "inference_enabled": False,
            "note": (
                "Self-hosted Ollama assignment; requires INTELLIGENCE_CORE_ENABLED=true, "
                "OLLAMA_BASE_URL, and an explicit OLLAMA_MODEL."
            ),
        }

    model_env = "MARKET_MIND_PREMIUM_MODEL" if tier == "premium" else "MARKET_MIND_BASIC_MODEL"
    model = str(env.get(model_env, "")).strip()
    api_key_configured = bool(str(env.get("INCEPTION_API_KEY", "")).strip())
    configured = bool(enabled and api_key_configured and model)

    return {
        "agent_id": agent_id,
        "tier": tier,
        "provider": CLOUD_PROVIDER,
        "model": model or None,
        "configured": configured,
        "credential_configured": api_key_configured,
        "endpoint_configured": True,
        "tier_env": model_env,
        "reason": None if configured else "provider_not_configured",
        "inference_enabled": False,
        "note": (
            "Assignment metadata only; inference is enabled only after the gateway "
            "invokes the explicitly configured provider."
        ),
    }


def model_tier_manifest(environ=None) -> dict:
    """Return non-secret provider and tier configuration readiness."""
    env = os.environ if environ is None else environ
    enabled = str(env.get("INTELLIGENCE_CORE_ENABLED", "false")).strip().lower() == "true"
    provider = _selected_provider(env)

    if provider == OLLAMA_PROVIDER:
        base_url = str(env.get("OLLAMA_BASE_URL", "")).strip()
        model = str(env.get("OLLAMA_MODEL", "")).strip()
        ready = bool(enabled and base_url and model)
        return {
            "provider": OLLAMA_PROVIDER,
            "cloud_only": False,
            "senior_agent_count": len(SENIOR_AGENT_IDS),
            "standard_agent_count": AGENT_COUNT - len(SENIOR_AGENT_IDS),
            "premium_model_configured": bool(model),
            "standard_model_configured": bool(model),
            "credential_configured": False,
            "endpoint_configured": bool(base_url),
            "gateway_enabled": enabled,
            "ready": ready,
            "inference_enabled": False,
            "note": (
                "Readiness reports configuration presence only; a provider health check "
                "and successful request are still required."
            ),
        }

    premium_model = str(env.get("MARKET_MIND_PREMIUM_MODEL", "")).strip()
    basic_model = str(env.get("MARKET_MIND_BASIC_MODEL", "")).strip()
    key_configured = bool(str(env.get("INCEPTION_API_KEY", "")).strip())
    provider_valid = provider == CLOUD_PROVIDER
    return {
        "provider": provider if provider_valid else ("none" if not provider else "unsupported"),
        "cloud_only": provider_valid,
        "senior_agent_count": len(SENIOR_AGENT_IDS),
        "standard_agent_count": AGENT_COUNT - len(SENIOR_AGENT_IDS),
        "premium_model_configured": bool(premium_model) if provider_valid else False,
        "standard_model_configured": bool(basic_model) if provider_valid else False,
        "credential_configured": key_configured if provider_valid else False,
        "endpoint_configured": provider_valid,
        "gateway_enabled": enabled,
        "ready": bool(provider_valid and premium_model and basic_model and key_configured and enabled),
        "inference_enabled": False,
        "note": (
            "Readiness reports configuration presence only; a provider health check "
            "and successful request are still required."
        ),
    }
