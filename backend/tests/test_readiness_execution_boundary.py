"""Regression test: /api/ready must not claim a running paper simulation.

Lifespan deliberately never initialises the paper engine
(app.state.paper_broker/paper_trader = None, routes never registered),
so execution.paper_trading_simulated must be False, like the other
execution-boundary flags.
"""
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from app.main import app


class ReadinessExecutionBoundaryTests(unittest.TestCase):
    def test_ready_does_not_claim_running_paper_simulation(self):
        with patch(
            "app.operational_routes.market_store.database_readiness",
            return_value={"status": "ready"},
        ), patch(
            "app.operational_routes.market_store.storage_headroom",
            return_value={"status": "ok"},
        ):
            with TestClient(app) as client:
                response = client.get("/api/ready")
        self.assertEqual(response.status_code, 200)
        execution = response.json()["execution"]
        self.assertFalse(execution["paper_trading"])
        self.assertFalse(execution["broker_execution"])
        self.assertFalse(execution["paper_trading_simulated"])
        self.assertFalse(execution["real_money"])


if __name__ == "__main__":
    unittest.main()
