"""Helpers for tests that must see routes behind FastAPI include_router wrappers."""
from __future__ import annotations

from types import SimpleNamespace


def iter_routes(routes):
    """Yield route-like objects, flattening FastAPI's deferred include wrappers.

    FastAPI 0.165+ can represent an included router as an ``_IncludedRouter``
    that has no ``path`` attribute. Tests that inspect authorization coverage
    must still see the underlying routes.
    """
    for route in routes:
        path = getattr(route, "path", None)
        if path is not None:
            yield route
            continue
        nested = getattr(route, "original_router", None)
        if nested is None:
            continue
        context = getattr(route, "include_context", None)
        prefix = getattr(context, "prefix", "") or ""
        for child in iter_routes(nested.routes):
            yield SimpleNamespace(
                path=prefix + child.path,
                methods=getattr(child, "methods", set()),
            )
