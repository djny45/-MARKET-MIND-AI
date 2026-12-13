"""Regression: LLM-core and news transports default to the no-redirect guard.

intelligence_core's injected opener defaults to http_guard.open_no_redirect
(tests still inject fakes); news fetching goes through the same guard so a
feed/source redirect can never bounce the server elsewhere. A blocked or
failed feed degrades to a per-source error item, never fabricated news.
"""
import inspect
import unittest
from unittest.mock import patch

from app import intelligence_core
from app.http_guard import RedirectBlocked, open_no_redirect
from app.news import ingest_news


class RedirectGuardDefaultTests(unittest.TestCase):
    def test_intelligence_core_defaults_to_no_redirect_opener(self):
        for fn in (intelligence_core.synthesize_research, intelligence_core.check_provider_health):
            self.assertIs(inspect.signature(fn).parameters["opener"].default, open_no_redirect)

    def test_blocked_redirect_feed_becomes_error_item_not_data(self):
        async def run():
            with patch("app.news.open_no_redirect", side_effect=RedirectBlocked("provider redirect blocked")):
                return await ingest_news({"Blocked Feed": "https://example.invalid/feed.xml"})

        import asyncio

        result = asyncio.run(run())
        self.assertEqual(result["count"], 1)
        self.assertIn("error", result["items"][0])
        self.assertEqual(result["items"][0]["source"], "Blocked Feed")

    def test_news_transport_uses_guard_with_timeout_kwarg(self):
        import app.news as news

        seen = {}

        class FakeResponse:
            status = 200

            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

            def read(self, _n):
                return b'<?xml version="1.0"?><rss><channel><item><title>T</title><link>https://example.invalid/a</link></item></channel></rss>'

        def fake_open(request, timeout=None):
            seen["timeout"] = timeout
            seen["url"] = request.full_url
            return FakeResponse()

        import asyncio

        with patch("app.news.open_no_redirect", side_effect=fake_open):
            items = asyncio.run(news.fetch_feed("Src", "https://example.invalid/feed.xml", timeout=3))
        self.assertEqual(seen["timeout"], 3)
        self.assertEqual(items[0]["title"], "T")
        self.assertEqual(items[0]["source"], "Src")


if __name__ == "__main__":
    unittest.main()
