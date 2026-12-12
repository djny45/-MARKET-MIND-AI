"""Redirect-safe HTTP transport for fixed-host provider adapters.

The provider URL is constructed from a fixed host/path allowlist, but the
standard library follows redirects automatically. A compromised or
misconfigured provider could therefore redirect a request to an arbitrary
internal address (SSRF). Provider transports must use this module instead of
``urllib.request.urlopen`` so redirects are never followed.
"""
from __future__ import annotations

import urllib.error
import urllib.request


class RedirectBlocked(urllib.error.URLError):
    """Raised when a provider responds with an HTTP redirect."""


class _NoRedirectHandler(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        # Do not include newurl: it may be attacker-controlled and should not
        # be reflected into logs or API responses.
        raise RedirectBlocked("provider redirect blocked")


def open_no_redirect(request: urllib.request.Request, *, timeout: float):
    """Open a request without following redirects.

    The returned response is a normal context-managed urllib response. A
    redirect is surfaced as :class:`RedirectBlocked`, which callers already
    handle through their ``URLError`` failure path.
    """
    opener = urllib.request.build_opener(_NoRedirectHandler())
    return opener.open(request, timeout=timeout)
