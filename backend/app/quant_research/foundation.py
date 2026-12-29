"""Shared numerical validation and reproducibility helpers for quant research."""
from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from decimal import Decimal
from typing import Any

import numpy as np

QUANT_RESEARCH_BOUNDARY = (
    "educational_research_only_no_broker_no_order_execution_no_model_weight_training"
)


class QuantResearchError(ValueError):
    """Raised for invalid inputs or unreliable numerical estimates."""


def _numeric_array(values: Any, name: str) -> np.ndarray:
    """Convert to float array, rejecting bool/string/complex leaves.

    ``np.asarray(..., dtype=float)`` silently maps True->1.0 and "0.1"->0.1;
    neither is a genuine numeric research observation. Decimal leaves remain
    accepted for internal callers.
    """
    def _leaves(v: Any):
        if isinstance(v, (list, tuple)):
            for item in v:
                yield from _leaves(item)
        elif isinstance(v, np.ndarray):
            yield from v.ravel().tolist()
        else:
            yield v

    if isinstance(values, (list, tuple, np.ndarray)):
        for leaf in _leaves(values):
            if isinstance(leaf, (bool, np.bool_)) or isinstance(leaf, (str, bytes, complex, np.complexfloating)) or leaf is None:
                raise QuantResearchError(f"{name} must be numeric")
            if not isinstance(leaf, (int, float, Decimal, np.integer, np.floating)):
                raise QuantResearchError(f"{name} must be numeric")
    try:
        return np.asarray(values, dtype=float)
    except (TypeError, ValueError) as exc:
        raise QuantResearchError(f"{name} must be numeric") from exc


def as_1d_array(values: Any, name: str = "series", *, min_length: int = 2) -> np.ndarray:
    arr = _numeric_array(values, name)
    if arr.ndim != 1 or arr.size < min_length:
        raise QuantResearchError(f"{name} must be a 1-D array of at least {min_length} finite numbers")
    if not np.all(np.isfinite(arr)):
        raise QuantResearchError(f"{name} contains non-finite values")
    return arr


def as_matrix(rows: Any, name: str = "matrix", *, min_rows: int = 2, min_cols: int = 2) -> np.ndarray:
    arr = _numeric_array(rows, name)
    if arr.ndim != 2 or arr.shape[0] < min_rows or arr.shape[1] < min_cols:
        raise QuantResearchError(f"{name} must be a 2-D numeric matrix with at least {min_rows} rows and {min_cols} columns")
    if not np.all(np.isfinite(arr)):
        raise QuantResearchError(f"{name} contains non-finite values")
    return arr


def returns_from_prices(prices: Any, name: str = "prices") -> np.ndarray:
    arr = as_1d_array(prices, name, min_length=3)
    if np.any(arr <= 0):
        raise QuantResearchError(f"{name} must be strictly positive prices")
    return np.diff(arr) / arr[:-1]


def log_returns_from_prices(prices: Any, name: str = "prices") -> np.ndarray:
    arr = as_1d_array(prices, name, min_length=3)
    if np.any(arr <= 0):
        raise QuantResearchError(f"{name} must be strictly positive prices")
    return np.diff(np.log(arr))


def reproducible_seed(seed: int | None, *parts: Any) -> int:
    if seed is not None:
        if isinstance(seed, bool) or not isinstance(seed, int) or not 0 <= seed < 2**32:
            raise QuantResearchError("seed must be an integer between 0 and 2**32-1")
        return seed
    digest = hashlib.sha256(json.dumps(parts, sort_keys=True, default=str).encode("utf-8")).digest()
    return int.from_bytes(digest[:4], "big")


def dataset_fingerprint(*arrays: Any) -> str:
    hasher = hashlib.sha256()
    for arr in arrays:
        np_arr = np.asarray(arr, dtype=float)
        hasher.update(str(np_arr.shape).encode("ascii"))
        hasher.update(np_arr.tobytes())
    return hasher.hexdigest()


def result_envelope(
    method: str,
    payload: dict[str, Any],
    *,
    inputs: dict[str, Any] | None = None,
    data_status: str = "CALLER_SUPPLIED_RESEARCH_SERIES",
) -> dict[str, Any]:
    """Attach provenance, reproducibility and boundary metadata to every result."""
    return {
        "method": method,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "data_status": data_status,
        "boundary": QUANT_RESEARCH_BOUNDARY,
        "inputs": inputs or {},
        **payload,
    }
