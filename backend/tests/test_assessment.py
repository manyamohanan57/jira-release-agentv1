import unittest

from app.agent.graph import _extract_json
from app.jira.jira_tools import _is_substantive, _parse_comment
from app.reports.generator import render_markdown_report
from app.services.decision_engine import compute_overall_decision
from app.services.evidence_validator import (
    ReleaseReport,
    RequirementEvaluation,
    TargetSpec,
    TokenUsage,
    validate_evidence_scope,
)


def _req(req_id: str, decision: str, mandatory: bool = True) -> RequirementEvaluation:
    return RequirementEvaluation(
        requirement_id=req_id,
        jira_key=f"REL-{req_id[-2:]}",
        summary=f"Summary for {req_id}",
        mandatory=mandatory,
        decision=decision,  # type: ignore[arg-type]
        explanation="Test explanation",
        evidence_refs=["REL-99 comment #1"],
    )


class TestDecisionEngine(unittest.TestCase):
    def test_ready_when_all_pass(self) -> None:
        reqs = [_req("REQ-01", "PASS"), _req("REQ-02", "PASS")]
        self.assertEqual(compute_overall_decision(reqs), "READY")

    def test_blocked_when_any_mandatory_fails(self) -> None:
        reqs = [
            _req("REQ-01", "PASS"),
            _req("REQ-02", "INSUFFICIENT_EVIDENCE"),
            _req("REQ-03", "FAIL"),
        ]
        self.assertEqual(compute_overall_decision(reqs), "BLOCKED")

    def test_needs_review_when_no_fail_and_some_insufficient(self) -> None:
        reqs = [_req("REQ-01", "PASS"), _req("REQ-02", "INSUFFICIENT_EVIDENCE")]
        self.assertEqual(compute_overall_decision(reqs), "NEEDS_REVIEW")

    def test_needs_review_when_empty(self) -> None:
        self.assertEqual(compute_overall_decision([]), "NEEDS_REVIEW")


class TestEvidenceValidator(unittest.TestCase):
    def setUp(self) -> None:
        self.target = TargetSpec(
            release="R2.4",
            commit="b7a91f2",
            prompt="p7",
            environment="production",
            service="atlas-assistant",
        )

    def test_exact_match_passes(self) -> None:
        ok, mismatches = validate_evidence_scope(
            {
                "release": "R2.4",
                "commit": "b7a91f2",
                "prompt": "p7",
                "environment": "production",
                "service": "atlas-assistant",
            },
            self.target,
            require_prompt=True,
        )
        self.assertTrue(ok)
        self.assertEqual(mismatches, [])

    def test_commit_and_env_mismatch_detected(self) -> None:
        ok, mismatches = validate_evidence_scope(
            {
                "release": "R2.4",
                "commit": "abc1234",
                "prompt": "p7",
                "environment": "staging",
                "service": "atlas-assistant",
            },
            self.target,
            require_prompt=True,
        )
        self.assertFalse(ok)
        self.assertEqual(len(mismatches), 2)

    def test_prompt_mismatch_detected_when_required(self) -> None:
        ok, mismatches = validate_evidence_scope(
            {
                "release": "R2.4",
                "commit": "b7a91f2",
                "prompt": "p6",
                "environment": "production",
                "service": "atlas-assistant",
            },
            self.target,
            require_prompt=True,
        )
        self.assertFalse(ok)
        self.assertIn("prompt", mismatches[0])


class TestCommentParsingAndReport(unittest.TestCase):
    def test_extract_json_from_model_text(self) -> None:
        parsed = _extract_json(
            'Here is the result:\n{"target":{"release":"R2.4"}, "requirements":[]}'
        )
        self.assertEqual(parsed["target"]["release"], "R2.4")

    def test_parse_recorded_event_comment(self) -> None:
        raw = {
            "id": "1001",
            "body": (
                "Recorded event 2026-11-08T14:00:00+05:30 | actor Priya Nair | role QA Lead\n"
                "Completed regression run REG-804: 146 of 146 cases pass."
            ),
        }
        parsed = _parse_comment(raw, index=4)
        self.assertEqual(parsed["actor"], "Priya Nair")
        self.assertEqual(parsed["role"], "QA Lead")
        self.assertEqual(parsed["recorded_timestamp"], "2026-11-08T14:00:00+05:30")
        self.assertTrue(_is_substantive(parsed))

    def test_render_markdown_report(self) -> None:
        report = ReleaseReport(
            project_key="REL",
            dataset_scope="tyn-release-assessment-v2",
            target_release="R2.4",
            overall_decision="BLOCKED",
            requirements=[_req("REQ-01", "PASS"), _req("REQ-02", "FAIL")],
            trace=[],
            execution_time_seconds=12.34,
            token_usage=TokenUsage(input_tokens=100, output_tokens=50, total_tokens=150),
        )
        md = render_markdown_report(report)
        self.assertIn("Overall Decision:** **BLOCKED**", md)
        self.assertIn("REQ-01", md)
        self.assertIn("150 total", md)


if __name__ == "__main__":
    unittest.main()
