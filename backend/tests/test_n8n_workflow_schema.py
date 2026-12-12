"""Regression test: one canonical DDL for n8n_workflow_drafts.

Previously n8n_workflow_lifecycle and n8n_reviewer_security each carried
their own CREATE TABLE copy for the same table (drift risk). Both must now
execute the shared constants from app.n8n_workflow_schema.
"""
import os
import tempfile
import unittest
from unittest.mock import patch

from app import n8n_reviewer_security, n8n_workflow_lifecycle, n8n_workflow_schema


class N8nWorkflowSchemaTests(unittest.TestCase):
    def test_both_modules_use_the_same_canonical_ddl_objects(self):
        self.assertIs(
            n8n_workflow_lifecycle.N8N_WORKFLOW_DRAFTS_DDL,
            n8n_workflow_schema.N8N_WORKFLOW_DRAFTS_DDL,
        )
        self.assertIs(
            n8n_reviewer_security.N8N_WORKFLOW_DRAFTS_DDL,
            n8n_workflow_schema.N8N_WORKFLOW_DRAFTS_DDL,
        )
        self.assertIs(
            n8n_workflow_lifecycle.N8N_WORKFLOW_REVIEWS_DDL,
            n8n_workflow_schema.N8N_WORKFLOW_REVIEWS_DDL,
        )
        self.assertIs(
            n8n_reviewer_security.N8N_WORKFLOW_IMPORTS_DDL,
            n8n_workflow_schema.N8N_WORKFLOW_IMPORTS_DDL,
        )

    def test_both_connects_create_compatible_drafts_table(self):
        with tempfile.TemporaryDirectory() as temp:
            db_path = os.path.join(temp, "n8n.sqlite")
            env = {"MARKET_MIND_DB": db_path}
            with patch.dict(os.environ, env):
                lifecycle_db = n8n_workflow_lifecycle._connect()
                try:
                    lifecycle_columns = [
                        row[1]
                        for row in lifecycle_db.execute(
                            "PRAGMA table_info(n8n_workflow_drafts)"
                        )
                    ]
                finally:
                    lifecycle_db.close()
                reviewer_db = n8n_reviewer_security._connect()
                try:
                    reviewer_columns = [
                        row[1]
                        for row in reviewer_db.execute(
                            "PRAGMA table_info(n8n_workflow_drafts)"
                        )
                    ]
                    tables = {
                        row[0]
                        for row in reviewer_db.execute(
                            "SELECT name FROM sqlite_master WHERE type='table'"
                        )
                    }
                finally:
                    reviewer_db.close()
        self.assertEqual(lifecycle_columns, reviewer_columns)
        self.assertEqual(
            lifecycle_columns,
            [
                "draft_id", "agent_id", "title", "workflow_json",
                "workflow_sha256", "validation_json", "status",
                "created_at", "updated_at",
            ],
        )
        self.assertTrue(
            {"n8n_workflow_drafts", "n8n_workflow_reviews", "n8n_workflow_imports"} <= tables
        )


if __name__ == "__main__":
    unittest.main()
