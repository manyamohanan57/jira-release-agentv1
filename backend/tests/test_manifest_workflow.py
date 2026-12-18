import json
import unittest
from unittest.mock import patch

from app.agent.graph import run_assessment_agent
from app.config import Settings
from app.jira.client import text_to_adf


TARGET = {"release": "R2.4", "commit": "abc123", "service": "assistant", "environment": "production", "prompt": "p7"}


class FakeJira:
    """Small Jira-shaped fixture; production assessment never reads the dataset file."""

    def __init__(self, *args):
        self.issues = {
            "TST-1": self.issue("TST-1", "MANIFEST", "manifest", ["REQ-01", "REQ-02"], ["TST-2", "TST-3"], f"Target: {json.dumps(TARGET)}"),
            "TST-2": self.issue("TST-2", "REQ-01", "requirement", ["REC-1"], ["TST-1", "TST-4"], f"Requirement ID: REQ-01\nTarget: {json.dumps(TARGET)}\nMandatory: yes\nAcceptance criterion: Tests must pass."),
            "TST-3": self.issue("TST-3", "REQ-02", "requirement", ["REC-2"], ["TST-1", "TST-5"], f"Requirement ID: REQ-02\nTarget: {json.dumps(TARGET)}\nMandatory: yes\nAcceptance criterion: Tests must pass."),
            "TST-4": self.issue("TST-4", "REC-1", "evidence", [], ["TST-2"], "Test result"),
            "TST-5": self.issue("TST-5", "REC-2", "evidence", [], ["TST-3"], "Test result"),
        }

    @staticmethod
    def issue(key, source, kind, source_links, jira_links, body):
        description = f"Source ID: {source}\nLinked Source IDs: {', '.join(source_links) or 'None'}\n---\n{body}"
        return {"key": key, "fields": {"project": {"key": "TST"}, "labels": ["scope", f"rr-{kind}"],
                "summary": f"[{source}] Example", "description": text_to_adf(description),
                "status": {"name": "Done"}, "issuelinks": [{"outwardIssue": {"key": k}, "type": {"name": "Relates"}} for k in jira_links]}}

    def search_jql(self, jql, **kwargs):
        return [self.issues["TST-1"]]

    def get_issue(self, key):
        return self.issues[key]

    def get_all_comments(self, key):
        if key not in {"TST-4", "TST-5"}:
            return []
        environment = "production" if key == "TST-4" else "staging"
        body = f"Recorded event 2026-11-08T14:00:00+05:30 | actor QA Tester | role QA Lead\nTest run: release R2.4; commit abc123; service assistant; environment {environment}. All cases pass."
        return [{"id": f"{key}-comment", "body": text_to_adf(body)}]


class TestAgentWorkflow(unittest.TestCase):
    def setUp(self):
        self.settings = Settings(jira_url="https://example.invalid", jira_email="test@example.invalid", jira_api_token="fake", jira_project_key="TST", dataset_label="scope", llm_provider="gemini", gemini_api_key="fake")

    @staticmethod
    def evaluate(prompt, tools, *, skip_second=False, pass_second=False):
        first = "Requirement: REQ-01," in prompt
        req_key = "TST-2" if first else "TST-3"
        evidence_key = "TST-4" if first else "TST-5"
        tools["get_issue_comments"](req_key)
        if first or not skip_second:
            tools["get_issue_comments"](evidence_key)
        decision = "PASS" if first or pass_second else "INSUFFICIENT_EVIDENCE"
        return json.dumps({
            "requirement_id": "REQ-01" if first else "REQ-02", "jira_key": req_key,
            "summary": "Example", "mandatory": False, "decision": decision,
            "explanation": "Recorded result checked.", "evidence_refs": [f"{evidence_key} comment #1"],
            "outstanding_items": ["Production test needed"] if decision == "INSUFFICIENT_EVIDENCE" else [],
        }), 0, 0, 0

    def run_fixture(self, **kwargs):
        with patch("app.agent.graph.JiraClient", FakeJira), patch("app.agent.graph._run_gemini_loop", side_effect=lambda cfg, prompt, tools, max_steps, trace: self.evaluate(prompt, tools, **kwargs)):
            return run_assessment_agent(settings=self.settings)

    def test_manifest_coverage_and_scope(self):
        report = self.run_fixture()
        self.assertEqual([r.decision for r in report.requirements], ["PASS", "INSUFFICIENT_EVIDENCE"])
        self.assertTrue(all(r.mandatory for r in report.requirements))
        self.assertEqual(report.overall_decision, "NEEDS_REVIEW")
        self.assertEqual(report.investigation_errors, [])
        self.assertIn("Jira comment ID", report.requirements[0].evidence_refs[0])

    def test_unread_linked_evidence_cannot_be_accepted(self):
        report = self.run_fixture(skip_second=True, pass_second=True)
        self.assertEqual(len(report.requirements), 2)
        self.assertEqual(report.requirements[1].decision, "INSUFFICIENT_EVIDENCE")
        self.assertIn("not investigated", report.investigation_errors[0])
        self.assertEqual(report.overall_decision, "NEEDS_REVIEW")

    def test_wrong_scope_cannot_pass(self):
        report = self.run_fixture(pass_second=True)
        self.assertEqual(report.requirements[1].decision, "INSUFFICIENT_EVIDENCE")
        self.assertIn("Inapplicable citation", report.investigation_errors[0])
        self.assertEqual(report.overall_decision, "NEEDS_REVIEW")


if __name__ == "__main__":
    unittest.main()
