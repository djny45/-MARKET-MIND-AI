"""API tests for append-only per-worker configuration versions."""
import os
import tempfile
import unittest

os.environ.setdefault("MARKET_MIND_DB", tempfile.mkdtemp() + "/agent-config-api.db")

from fastapi.testclient import TestClient

from app.authorization import required_role_for_path
from app.main import app
from app.workers import list_workers

WORKER = list_workers()[0]["id"]


class AgentConfigApiTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.env = unittest.mock.patch.dict(
            os.environ, {"MARKET_MIND_DB": os.path.join(self.temp.name, "cfg.db")}
        )
        self.env.start()
        self.client = TestClient(app)

    def tearDown(self):
        self.client.close()
        self.env.stop()
        self.temp.cleanup()

    def _create(self, **overrides):
        body = {
            "config": {"prompt_ref": "p1", "skills": ["s1"]},
            "source_kind": "improvement_proposal",
            "source_ref": "proposal-123",
            "rationale": "approved after staging",
        }
        body.update(overrides)
        return self.client.post(f"/api/workers/{WORKER}/config-versions", json=body)

    def test_create_list_current_and_exact_version(self):
        created = self._create()
        self.assertEqual(created.status_code, 200, created.text)
        self.assertEqual(created.json()["version"], 1)
        self.assertEqual(created.json()["actor"], "local-operator")
        self.assertEqual(created.json()["config"], {"prompt_ref": "p1", "skills": ["s1"]})

        listed = self.client.get(f"/api/workers/{WORKER}/config-versions")
        self.assertEqual(listed.status_code, 200)
        self.assertEqual(listed.json()["total_versions"], 1)
        self.assertEqual(listed.json()["versions"][0]["version"], 1)

        current = self.client.get(f"/api/workers/{WORKER}/config-versions/current")
        self.assertEqual(current.status_code, 200)
        self.assertEqual(current.json()["current"]["version"], 1)

        exact = self.client.get(f"/api/workers/{WORKER}/config-versions/1")
        self.assertEqual(exact.status_code, 200)
        self.assertEqual(exact.json()["source_ref"], "proposal-123")

    def test_missing_version_is_404_and_invalid_worker_is_400(self):
        self.assertEqual(
            self.client.get(f"/api/workers/{WORKER}/config-versions/99").status_code,
            404,
        )
        self.assertEqual(
            self.client.get("/api/workers/not-a-worker/config-versions").status_code,
            400,
        )
        self.assertEqual(
            self._create().status_code,
            200,
        )
        self.assertEqual(
            self.client.post(
                "/api/workers/not-a-worker/config-versions",
                json={
                    "config": {},
                    "source_kind": "manual_review",
                    "source_ref": "review-1",
                },
            ).status_code,
            400,
        )

    def test_invalid_payload_is_rejected(self):
        self.assertEqual(
            self.client.post(
                f"/api/workers/{WORKER}/config-versions",
                json={"config": ["not", "an", "object"], "source_kind": "manual_review", "source_ref": "r"},
            ).status_code,
            422,
        )
        self.assertEqual(
            self._create(source_kind="auto_deploy").status_code,
            400,
        )

    def test_agent_configuration_policy_is_operator_only(self):
        for method in ("GET", "POST"):
            self.assertEqual(
                required_role_for_path(
                    f"/api/workers/{WORKER}/config-versions", method
                ),
                ("operator", "agent_configuration"),
            )


if __name__ == "__main__":
    unittest.main()
