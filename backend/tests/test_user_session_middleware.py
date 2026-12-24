import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from app.auth_crypto import hash_password, hash_session_token
from app import user_auth
from app.user_session_middleware import UserSessionAuthMiddleware


class UserSessionAuthMiddlewareTests(unittest.IsolatedAsyncioTestCase):
    async def _call(self, path="/api/workers", method="GET", cookies="", csrf="", origin=""):
        captured = {"status": None}

        async def app(scope, receive, send):
            await send({"type": "http.response.start", "status": 204, "headers": []})
            await send({"type": "http.response.body", "body": b""})

        async def receive():
            return {"type": "http.request", "body": b"", "more_body": False}

        async def send(message):
            if message["type"] == "http.response.start":
                captured["status"] = message["status"]

        headers = []
        if cookies:
            headers.append((b"cookie", cookies.encode()))
        if csrf:
            headers.append((b"x-csrf-token", csrf.encode()))
        if origin:
            headers.append((b"origin", origin.encode()))
        scope = {
            "type": "http", "asgi": {"version": "3.0"}, "http_version": "1.1",
            "method": method, "scheme": "http", "path": path, "raw_path": path.encode(),
            "query_string": b"", "headers": headers, "server": ("test", 80),
            "client": ("127.0.0.1", 1234),
        }
        await UserSessionAuthMiddleware(app)(scope, receive, send)
        return captured["status"]

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = Path(self.tmp.name) / "auth.db"
        users = json.dumps([
            {
                "username": username,
                "password_hash": hash_password("a long test password"),
                "role": role,
            }
            for username, role in (
                ("admin", "admin"),
                ("operator", "operator"),
                ("analyst", "analyst"),
            )
        ])
        self.env = {
            "MARKET_MIND_USER_AUTH": "true",
            "MARKET_MIND_USERS": users,
            "MARKET_MIND_DB": str(self.db),
        }
        self.session = user_auth.create_user_session({"username": "admin", "role": "admin"}, self.env)
        self.cookies = f"mm_session={self.session['session_token']}; mm_csrf={self.session['csrf_token']}"
        self.operator_session = user_auth.create_user_session(
            {"username": "operator", "role": "operator"}, self.env
        )
        self.operator_cookies = (
            f"mm_session={self.operator_session['session_token']}; "
            f"mm_csrf={self.operator_session['csrf_token']}"
        )
        self.analyst_session = user_auth.create_user_session(
            {"username": "analyst", "role": "analyst"}, self.env
        )
        self.analyst_cookies = (
            f"mm_session={self.analyst_session['session_token']}; "
            f"mm_csrf={self.analyst_session['csrf_token']}"
        )

    def tearDown(self):
        self.tmp.cleanup()

    async def test_disabled_middleware_is_a_noop(self):
        with patch.dict(os.environ, {"MARKET_MIND_USER_AUTH": "false"}, clear=False):
            self.assertEqual(await self._call(), 204)

    async def test_missing_session_is_rejected(self):
        with patch.dict(os.environ, self.env, clear=False):
            self.assertEqual(await self._call(), 401)

    async def test_valid_session_is_accepted(self):
        with patch.dict(os.environ, self.env, clear=False):
            self.assertEqual(await self._call(cookies=self.cookies), 204)

    async def test_skill_use_review_routes_require_operator_role(self):
        post_path = "/api/workers/worker_001/tasks/task_001/skill-use-review"
        get_path = "/api/workers/worker_001/skill-use-evidence/evidence_001/reviews"
        with patch.dict(os.environ, self.env, clear=False):
            self.assertEqual(
                await self._call(path=post_path, method="POST",
                                 cookies=self.analyst_cookies,
                                 csrf=self.analyst_session["csrf_token"]),
                403,
            )
            self.assertEqual(
                await self._call(path=get_path, method="GET",
                                 cookies=self.analyst_cookies),
                403,
            )
            self.assertEqual(
                await self._call(path=post_path, method="POST",
                                 cookies=self.operator_cookies,
                                 csrf=self.operator_session["csrf_token"]),
                204,
            )
            self.assertEqual(
                await self._call(path=get_path, method="GET",
                                 cookies=self.operator_cookies),
                204,
            )


    async def test_skill_review_routes_enforce_roles_through_fastapi_stack(self):
        from fastapi.testclient import TestClient
        from app.main import app

        post_path = "/api/workers/worker_001/tasks/missing-task/skill-use-review"
        get_path = "/api/workers/worker_001/skill-use-evidence/missing-evidence/reviews"
        payload = {
            "decision": "accepted",
            "rubric_version": "skill-use-review-v1",
            "evidence_refs": ["task:missing-task"],
            "rationale": "Integration test only",
        }
        with patch.dict(os.environ, self.env, clear=False):
            with TestClient(app) as client:
                # Missing credentials must be rejected by the real app middleware.
                self.assertEqual(client.get(get_path).status_code, 401)
                self.assertEqual(client.post(post_path, json=payload).status_code, 401)

                # An analyst must not reach either operator-only route.
                client.cookies.set("mm_session", self.analyst_session["session_token"])
                client.cookies.set("mm_csrf", self.analyst_session["csrf_token"])
                self.assertEqual(client.get(get_path).status_code, 403)
                self.assertEqual(
                    client.post(
                        post_path, json=payload,
                        headers={"X-CSRF-Token": self.analyst_session["csrf_token"]},
                    ).status_code,
                    403,
                )

                # A valid operator reaches both route handlers. GET returns the
                # empty review list; POST reaches task lookup and returns 404.
                client.cookies.clear()
                client.cookies.set("mm_session", self.operator_session["session_token"])
                client.cookies.set("mm_csrf", self.operator_session["csrf_token"])
                self.assertEqual(client.get(get_path).status_code, 200)
                self.assertEqual(
                    client.post(
                        post_path, json=payload,
                        headers={"X-CSRF-Token": self.operator_session["csrf_token"]},
                    ).status_code,
                    404,
                )

    async def test_write_requires_csrf(self):
        with patch.dict(os.environ, self.env, clear=False):
            self.assertEqual(
                await self._call(method="POST", cookies=self.cookies), 403
            )
            self.assertEqual(
                await self._call(method="POST", cookies=self.cookies, csrf=self.session["csrf_token"]),
                204,
            )

    async def test_strict_mode_requires_origin_on_writes(self):
        env = dict(self.env, ENV_VALIDATION_STRICT="1", FRONTEND_ORIGINS="https://app.example")
        with patch.dict(os.environ, env, clear=False):
            self.assertEqual(
                await self._call(method="POST", cookies=self.cookies, csrf=self.session["csrf_token"]),
                403,
            )
            self.assertEqual(
                await self._call(
                    method="POST", cookies=self.cookies,
                    csrf=self.session["csrf_token"], origin="https://app.example",
                ),
                204,
            )

    async def test_untrusted_forwarded_headers_are_stripped_by_default(self):
        from backend.app.user_session_middleware import _FORWARDED_HEADERS, _strip_untrusted_forwarded_headers
        for name in _FORWARDED_HEADERS:
            scope = {
                "headers": [(b"x-forwarded-for", b"10.9.8.7"), (name, b"custom")],
                "client": ("127.0.0.1", 1234),
            }
            _strip_untrusted_forwarded_headers(scope)
            remaining = [n for n, _ in scope["headers"]]
            self.assertNotIn(name, remaining)
        with patch.dict(os.environ, {"MARKET_MIND_TRUSTED_PROXY_COUNT": "2"}):
            scope = {"headers": [(b"x-forwarded-for", b"10.9.8.7")], "client": ("127.0.0.1", 1234)}
            _strip_untrusted_forwarded_headers(scope)
            self.assertTrue(any(n == b"x-forwarded-for" for n, _ in scope["headers"]))

    async def test_expired_session_is_rejected_at_http_layer(self):
        import sqlite3
        with sqlite3.connect(self.env["MARKET_MIND_DB"]) as db:
            db.execute(
                "UPDATE auth_sessions SET idle_expires_at=? WHERE session_token_hash=?",
                (0, hash_session_token(self.session["session_token"])),
            )
        with patch.dict(os.environ, self.env, clear=False):
            self.assertEqual(await self._call(cookies=self.cookies), 401)

    async def test_health_and_login_are_exempt(self):
        with patch.dict(os.environ, self.env, clear=False):
            self.assertEqual(await self._call(path="/api/health"), 204)
            self.assertEqual(await self._call(path="/api/auth/login", method="POST"), 204)

    async def test_login_rejects_an_explicit_cross_site_origin(self):
        env = dict(self.env, FRONTEND_ORIGINS="https://app.example")
        with patch.dict(os.environ, env, clear=False):
            self.assertEqual(
                await self._call(path="/api/auth/login", method="POST",
                                 origin="https://evil.example"), 403)
            self.assertEqual(
                await self._call(path="/api/auth/login", method="POST",
                                 origin="https://app.example"), 204)
            # API clients without an Origin header keep working.
            self.assertEqual(
                await self._call(path="/api/auth/login", method="POST"), 204)

    async def test_logout_and_writes_keep_csrf_and_origin_requirements(self):
        env = dict(self.env, FRONTEND_ORIGINS="https://app.example")
        with patch.dict(os.environ, env, clear=False):
            self.assertEqual(await self._call(path="/api/auth/logout", method="POST",
                                              cookies=self.cookies), 403)
            self.assertEqual(await self._call(path="/api/auth/logout", method="POST",
                                              cookies=self.cookies,
                                              csrf=self.session["csrf_token"]), 204)
            self.assertEqual(await self._call(path="/api/workers", method="POST",
                                              cookies=self.cookies, csrf="wrong"), 403)
            self.assertEqual(await self._call(path="/api/workers", method="POST",
                                              cookies="mm_session=invalid; mm_csrf=x", csrf="x"), 401)


if __name__ == "__main__":
    unittest.main()
