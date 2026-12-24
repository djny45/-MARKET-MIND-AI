import unittest

from app.skill_catalog import list_skills
from app.skill_integrity import (
    audit_catalog,
    audit_reference_skills,
    audit_workers,
    frontmatter,
    full_integrity_report,
)


class SkillIntegrityTests(unittest.TestCase):
    def test_frontmatter_parsing(self):
        meta = frontmatter("---\nname: demo\ndescription: A demo skill\n---\n# Body\n")
        self.assertEqual(meta["name"], "demo")
        self.assertEqual(meta["description"], "A demo skill")
        self.assertEqual(frontmatter("# no frontmatter"), {})

    def test_catalog_skills_are_valid(self):
        report = audit_catalog()
        self.assertEqual(report["count"], 326)
        self.assertEqual(report["issues"], [])
        self.assertEqual(report["activation"], "allowlisted_and_loadable")

    def test_reference_skills_are_present_but_not_registered(self):
        report = audit_reference_skills()
        self.assertEqual(report["count"], 89)
        self.assertEqual(report["issues"], [])
        self.assertEqual(report["activation"], "reference_only_not_registered")
        catalog_ids = {skill["id"] for skill in list_skills()}
        self.assertFalse(catalog_ids.intersection(entry["id"] for entry in report["entries"]))

    def test_workers_have_valid_metadata_and_resolvable_skills(self):
        report = audit_workers()
        self.assertEqual(report["count"], 550)
        self.assertEqual(report["departments"], 20)
        self.assertEqual(report["issues"], [])

    def test_full_report_counts_match_verified_inventory(self):
        report = full_integrity_report()
        self.assertEqual(report["catalog_skills"], 326)
        self.assertEqual(report["reference_skills"], 89)
        self.assertEqual(report["total_skill_definitions"], 415)
        self.assertEqual(report["workers"], 550)
        self.assertEqual(report["total_issues"], 0)
        self.assertFalse(report["brokerage_execution"])

    def test_runtime_audit_separates_assignment_from_execution(self):
        from app.skill_runtime_audit import skill_runtime_audit

        report = skill_runtime_audit()
        self.assertEqual(report["workers_total"], 550)
        self.assertEqual(report["catalog_skills_total"], 326)
        self.assertGreater(report["assigned_skill_count"], 0)
        self.assertEqual(report["unresolved_worker_skill_reference_count"], 0)
        self.assertFalse(report["execution_evidence"]["proven"])
        self.assertEqual(report["execution_evidence"]["status"], "not_instrumented")
        self.assertTrue(all(item["execution_proven"] is False for item in report["skills"]))
        self.assertEqual(
            sum(report["status_counts"].values()),
            report["catalog_skills_total"],
        )

    def test_runtime_audit_route_is_read_only(self):
        from fastapi.testclient import TestClient
        from app.main import app

        with TestClient(app) as client:
            response = client.get("/api/skills/runtime-audit")
        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertEqual(body["workers_total"], 550)
        self.assertFalse(body["execution_evidence"]["proven"])
        self.assertFalse(body["safety"]["broker_execution"])

    def test_integrity_route_exposes_the_same_read_only_report(self):
        from fastapi.testclient import TestClient
        from app.main import app

        with TestClient(app) as client:
            response = client.get("/api/skills/integrity")
        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertEqual(body["catalog_skills"], 326)
        self.assertEqual(body["workers"], 550)
        self.assertEqual(body["total_issues"], 0)
        self.assertFalse(body["brokerage_execution"])



    def test_agent_governance_overview_is_read_only_and_evidence_gated(self):
        from fastapi.testclient import TestClient
        from app.main import app

        with TestClient(app) as client:
            response = client.get("/api/agent-governance/overview")
        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertEqual(body["organization"]["worker_profile_count"], 550)
        self.assertEqual(body["organization"]["department_count"], 20)
        self.assertFalse(body["governance_enforcement"]["implemented"])
        self.assertFalse(body["governance_enforcement"]["automatic_restriction"])
        self.assertEqual(body["supervisor_review"]["decision_mode"], "advisory_only")
        self.assertEqual(body["self_improvement"]["capabilities"]["self_learning"], "reviewed_feedback_and_memory_scaffolding")
        self.assertFalse(body["self_improvement"]["production_self_update"])
        self.assertFalse(body["execution_boundary"]["broker_execution"])

if __name__ == "__main__":
    unittest.main()
