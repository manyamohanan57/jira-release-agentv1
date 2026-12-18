from app.services.evidence_validator import (
    OverallDecisionType,
    RequirementEvaluation,
)


def compute_overall_decision(
    requirements: list[RequirementEvaluation],
) -> OverallDecisionType:
    """Deterministically roll up mandatory requirement decisions.

    - BLOCKED if any mandatory requirement has decision FAIL.
    - NEEDS_REVIEW if none FAIL, and at least one mandatory requirement is INSUFFICIENT_EVIDENCE
      (or if no requirements were evaluated).
    - READY only if every mandatory requirement passes.
    """
    mandatory = [r for r in requirements if r.mandatory]
    if not mandatory:
        return "NEEDS_REVIEW"

    if any(r.decision == "FAIL" for r in mandatory):
        return "BLOCKED"
    if any(r.decision == "INSUFFICIENT_EVIDENCE" for r in mandatory):
        return "NEEDS_REVIEW"
    return "READY"
