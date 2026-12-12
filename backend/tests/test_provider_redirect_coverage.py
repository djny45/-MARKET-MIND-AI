"""Fixed-host provider transports must use the canonical no-redirect guard."""
import threading
import unittest
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from app import exchange_relay, public_data_backups
from app.http_guard import RedirectBlocked
from app.provider_adapters import ProviderError, open_no_redirect


class _TargetHandler(BaseHTTPRequestHandler):
    hits = 0

    def do_GET(self):  # noqa: N802 - stdlib handler name
        type(self).hits += 1
        self.send_response(200)
        self.end_headers()
        self.wfile.write(b"internal")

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


class ProviderRedirectCoverageTests(unittest.TestCase):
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

    @property
    def redirect_url(self) -> str:
        return f"http://127.0.0.1:{self.redirect.server_port}/public"

    def test_canonical_guard_blocks_redirect_without_hitting_target(self):
        with self.assertRaises(RedirectBlocked) as caught:
            open_no_redirect(urllib.request.Request(self.redirect_url), timeout=2)
        self.assertIn("redirect blocked", str(caught.exception))
        self.assertNotIn("internal-metadata", str(caught.exception))
        self.assertEqual(_TargetHandler.hits, 0)

    def test_exchange_relay_does_not_follow_redirects(self):
        with self.assertRaises(ProviderError):
            exchange_relay._raw_fetch(self.redirect_url)
        self.assertEqual(_TargetHandler.hits, 0)

    def test_backup_probe_does_not_follow_redirects(self):
        source = public_data_backups.BackupSource(
            category="test", name="redirect-test", provider="test",
            url=self.redirect_url, data_types=(), keyless=True, note="test",
        )
        result = public_data_backups._probe_one(source, timeout=2)
        self.assertEqual(result["status"], "unavailable")
        self.assertNotIn("internal-metadata", str(result))
        self.assertEqual(_TargetHandler.hits, 0)

    def test_all_fixed_host_adapters_use_guarded_transport(self):
        # These modules construct fixed provider URLs. They must not call
        # urllib.request.urlopen directly, which would follow redirects.
        app = Path(__file__).resolve().parents[1] / "app"
        for name in (
            "provider_adapters.py",
            "four_market_bars.py",
            "yahoo_finance_adapter.py",
            "public_data_backups.py",
            "exchange_intelligence.py",
            "exchange_relay.py",
            "stooq_adapter.py",
        ):
            source = (app / name).read_text(encoding="utf-8")
            self.assertNotIn("with urllib.request.urlopen(", source, name)
            self.assertIn("open_no_redirect", source, name)


if __name__ == "__main__":
    unittest.main()
