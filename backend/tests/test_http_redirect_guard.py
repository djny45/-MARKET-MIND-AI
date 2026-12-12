"""Fixed-host provider transports must not follow HTTP redirects."""
import threading
import unittest
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from app.http_guard import RedirectBlocked, open_no_redirect
from app.provider_adapters import ProviderError, UsEquitiesAdapter


class _TargetHandler(BaseHTTPRequestHandler):
    hits = 0

    def do_GET(self):  # noqa: N802 - stdlib handler name
        type(self).hits += 1
        self.send_response(200)
        self.end_headers()
        self.wfile.write(b"secret")

    def log_message(self, *args):
        pass


class _RedirectHandler(BaseHTTPRequestHandler):
    target = ""

    def do_GET(self):  # noqa: N802 - stdlib handler name
        self.send_response(302)
        self.send_header("Location", self.target)
        self.end_headers()

    def log_message(self, *args):
        pass


class HttpRedirectGuardTests(unittest.TestCase):
    def setUp(self):
        _TargetHandler.hits = 0
        self.target = ThreadingHTTPServer(("127.0.0.1", 0), _TargetHandler)
        self.redirect = ThreadingHTTPServer(("127.0.0.1", 0), _RedirectHandler)
        _RedirectHandler.target = (
            f"http://127.0.0.1:{self.target.server_port}/internal-metadata"
        )
        self.threads = [
            threading.Thread(target=server.serve_forever, daemon=True)
            for server in (self.target, self.redirect)
        ]
        for thread in self.threads:
            thread.start()

    def tearDown(self):
        for server in (self.target, self.redirect):
            server.shutdown()
            server.server_close()
        for thread in self.threads:
            thread.join(timeout=2)

    def redirect_url(self) -> str:
        return f"http://127.0.0.1:{self.redirect.server_port}/public"

    def test_direct_transport_blocks_redirect_and_never_hits_target(self):
        request = urllib.request.Request(self.redirect_url())
        with self.assertRaises(RedirectBlocked):
            open_no_redirect(request, timeout=2)
        self.assertEqual(_TargetHandler.hits, 0)

    def test_provider_adapter_surfaces_redirect_as_provider_error(self):
        adapter = UsEquitiesAdapter(timeout_seconds=2)
        with self.assertRaises(ProviderError) as caught:
            adapter._raw_get(self.redirect_url(), accept="application/json")
        self.assertIn("request failed", str(caught.exception))
        self.assertNotIn("internal-metadata", str(caught.exception))
        self.assertEqual(_TargetHandler.hits, 0)


if __name__ == "__main__":
    unittest.main()
