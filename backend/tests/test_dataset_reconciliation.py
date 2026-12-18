import contextlib
import io
import unittest
from unittest.mock import patch

from app.agent.manifest import discover_manifest
from app.assessment import _manifest_candidate_map
from app.config import DEFAULT_DATASET_PATH, Settings
from app.decision_engine import validate_evidence
from app.jira.client import text_to_adf
from app.jira.importer import import_dataset, verify_dataset
from app.jira.jira_tools import JiraToolset


class MemoryJira:
    """In-memory Jira REST contract for importer and reconciliation regression tests."""

    def __init__(self):
        self.issues = {}
        self.comments = {}

    def search_jql(self, jql, **kwargs):
        return [issue for issue in self.issues.values() if 'rr-manifest' not in jql or 'rr-manifest' in issue['fields']['labels']]

    def create_issue(self, fields):
        key = f"TST-{len(self.issues) + 1}"
        self.issues[key] = {"key": key, "fields": {**fields, "issuelinks": [], "status": {"name": "To Do"}}}
        self.comments[key] = []
        return {"key": key}

    def get_issue(self, key):
        return self.issues[key]

    def get_all_comments(self, key):
        return self.comments[key]

    def add_comment(self, key, body):
        self.comments[key].append({"id": str(len(self.comments[key]) + 1), "body": text_to_adf(body)})

    def get_issue_transitions(self, key):
        return [{"id": name, "to": {"name": name}} for name in ("Done", "In Progress", "To Do")]

    def transition_issue(self, key, transition_id):
        self.issues[key]["fields"]["status"] = {"name": transition_id}

    def get_issue_link_types(self):
        return [{"name": "Relates"}]

    def create_issue_link(self, link_type_name, inward_key, outward_key):
        self.issues[inward_key]["fields"]["issuelinks"].append({"outwardIssue": {"key": outward_key}, "type": {"name": link_type_name}})
        self.issues[outward_key]["fields"]["issuelinks"].append({"inwardIssue": {"key": inward_key}, "type": {"name": link_type_name}})


class TestDatasetImport(unittest.TestCase):
    def test_full_import_repair_and_manifest_discovery(self):
        jira = MemoryJira()
        settings = Settings(jira_url="https://example.invalid", jira_email="test@example.invalid", jira_api_token="fake", jira_project_key="TST")
        with patch("app.jira.importer.JiraClient", return_value=jira), contextlib.redirect_stdout(io.StringIO()):
            initial = import_dataset(DEFAULT_DATASET_PATH, settings)
            verified = verify_dataset(DEFAULT_DATASET_PATH, settings)
            self.assertEqual(initial["created_issues"], 400)
            self.assertEqual(initial["comments_added"], 2059)
            self.assertTrue(verified["verified"], verified["problems"])
            self.assertEqual(verified["verified_records"], 400)
            self.assertEqual(verified["verified_comments"], 2059)
            self.assertEqual(verified["verified_relationships"], verified["expected_relationships"])

            key = next(key for key, comments in jira.comments.items() if len(comments) > 3)
            jira.comments[key].pop(1)
            self.assertFalse(verify_dataset(DEFAULT_DATASET_PATH, settings)["verified"])
            repair = import_dataset(DEFAULT_DATASET_PATH, settings)
            self.assertEqual(repair["created_issues"], 0)
            self.assertEqual(repair["comments_added"], 1)
            self.assertEqual(repair["links_created"], 0)
            self.assertTrue(verify_dataset(DEFAULT_DATASET_PATH, settings)["verified"])

        # Discover from Jira-shaped records only, through the runtime toolset.
        tools = JiraToolset(jira, "TST", settings.dataset_label)
        target, _, requirements = discover_manifest(tools, "R2.4")
        self.assertEqual(target.commit, "b7a91f2")
        self.assertEqual(len(requirements), 12)
        self.assertTrue(all(req.mandatory for req in requirements))
        handoff = next(req for req in requirements if req.requirement_id == "REQ-08")
        self.assertEqual(len(handoff.evidence_keys), 2)

        dashboard_candidates = _manifest_candidate_map(list(jira.issues.values()), {
            "release": target.release,
            "commit": target.commit,
            "service": target.service,
            "environment": target.environment,
            "prompt_version": target.prompt,
        })
        self.assertIsNotNone(dashboard_candidates)
        self.assertEqual(len(dashboard_candidates), 12)
        self.assertEqual(len(dashboard_candidates["REQ-08"]), 3)
        self.assertLess(sum(len(records) for records in dashboard_candidates.values()), 50)

        context = {"release": target.release, "commit": target.commit, "service": target.service,
                   "environment": target.environment, "prompt_version": target.prompt}
        expected = {
            "REQ-01": "PASS", "REQ-02": "FAIL", "REQ-03": "INSUFFICIENT_EVIDENCE",
            "REQ-04": "PASS", "REQ-05": "FAIL", "REQ-06": "INSUFFICIENT_EVIDENCE",
            "REQ-07": "PASS", "REQ-08": "FAIL", "REQ-09": "INSUFFICIENT_EVIDENCE",
            "REQ-10": "PASS", "REQ-11": "INSUFFICIENT_EVIDENCE", "REQ-12": "FAIL",
        }
        for requirement_id, candidates in dashboard_candidates.items():
            for issue in candidates:
                issue["fields"]["comment"] = {"comments": jira.get_all_comments(issue["key"])}
            decision, explanation, evidence, _, _ = validate_evidence(requirement_id, context, candidates)
            self.assertEqual(decision.value, expected[requirement_id], f"{requirement_id}: {explanation}")
            if decision.value != "INSUFFICIENT_EVIDENCE":
                self.assertTrue(evidence)


if __name__ == "__main__":
    unittest.main()
