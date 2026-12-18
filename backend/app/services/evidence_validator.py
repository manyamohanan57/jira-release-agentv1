import re
from typing import Any, Literal

from pydantic import BaseModel, Field

DecisionType = Literal["PASS", "FAIL", "INSUFFICIENT_EVIDENCE"]
OverallDecisionType = Literal["READY", "NEEDS_REVIEW", "BLOCKED"]


class TargetSpec(BaseModel):
    release: str
    commit: str
    prompt: str
    environment: str
    service: str


class RequirementEvaluation(BaseModel):
    requirement_id: str
    jira_key: str
    summary: str
    mandatory: bool = True
    decision: DecisionType
    explanation: str
    evidence_refs: list[str] = Field(default_factory=list)
    outstanding_items: list[str] = Field(default_factory=list)


class AgentOutputSchema(BaseModel):
    target: TargetSpec
    requirements: list[RequirementEvaluation]


class ToolTraceStep(BaseModel):
    step: int
    tool_name: str
    args: dict[str, Any] = Field(default_factory=dict)
    result_summary: str
    timestamp: str


class TokenUsage(BaseModel):
    input_tokens: int = 0
    output_tokens: int = 0
    total_tokens: int = 0


class ReleaseReport(BaseModel):
    project_key: str
    dataset_scope: str
    target_release: str
    target: TargetSpec | None = None
    overall_decision: OverallDecisionType
    requirements: list[RequirementEvaluation]
    trace: list[ToolTraceStep]
    execution_time_seconds: float
    token_usage: TokenUsage | None = None
    model_provider: str | None = None
    model_name: str | None = None
    investigation_errors: list[str] = Field(default_factory=list)


def validate_evidence_scope(
    evidence: dict[str, str | None],
    target: TargetSpec,
    require_prompt: bool = False,
) -> tuple[bool, list[str]]:
    """Deterministically verify whether evidence metadata matches the target build."""
    mismatches: list[str] = []
    for field in ("release", "commit", "service", "environment"):
        expected = getattr(target, field)
        actual = evidence.get(field)
        if not actual or actual.strip().lower() != expected.strip().lower():
            mismatches.append(f"{field}: expected '{expected}', got '{actual}'")

    if require_prompt:
        actual_prompt = evidence.get("prompt")
        if not actual_prompt or actual_prompt.strip().lower() != target.prompt.strip().lower():
            mismatches.append(f"prompt: expected '{target.prompt}', got '{actual_prompt}'")

    return len(mismatches) == 0, mismatches


def extract_comment_scope(body: str) -> dict[str, str | None]:
    """Extract explicit scope from a recorded event, never from the ticket status."""
    scope: dict[str, str | None] = {}
    for field in ("release", "commit", "service", "environment", "prompt"):
        pattern = rf"\b{field}\s*(?:[:=]\s*|\s+)([\w-]+(?:\.[\w-]+)*)"
        match = re.search(pattern, body, flags=re.IGNORECASE)
        scope[field] = match.group(1) if match else None
    if not scope["environment"]:
        approval = re.search(r"\b(?:approval scope:\s*|for\s+)(production|staging)\b", body, re.IGNORECASE)
        if approval:
            scope["environment"] = approval.group(1)
    return scope


def validate_citations(
    evaluation: RequirementEvaluation,
    target: TargetSpec,
    comments: dict[str, list[dict[str, Any]]],
    allowed_keys: set[str],
    criterion: str,
) -> None:
    """Enforce that citations are real, relevant Jira events and applicable for a conclusive decision."""
    conclusive = evaluation.decision in {"PASS", "FAIL"}
    if conclusive and not evaluation.evidence_refs:
        raise ValueError("Conclusive decision requires cited Jira comments")
    require_prompt = bool(re.search(r"(?:deployed\s+prompt|prompt\s+version)", criterion, re.I))
    security_approval = bool(re.search(r"Security Owner", criterion, re.I))
    normalized = []
    for reference in evaluation.evidence_refs:
        match = re.fullmatch(r"([A-Z][A-Z0-9_]*-\d+) comment #(\d+)", reference.strip(), re.I)
        if not match:
            raise ValueError(f"Invalid citation format: {reference}")
        key, index = match.group(1).upper(), int(match.group(2))
        events = comments.get(key, [])
        if key not in allowed_keys or not 1 <= index <= len(events):
            raise ValueError(f"Citation was not retrieved from linked Jira evidence: {reference}")
        event = events[index - 1]
        if conclusive:
            if not all(event.get(field) for field in ("recorded_timestamp", "actor", "role")):
                raise ValueError(f"Citation lacks recorded scenario metadata: {reference}")
            valid, mismatches = validate_evidence_scope(extract_comment_scope(event["body"]), target, require_prompt)
            if not valid:
                raise ValueError(f"Inapplicable citation {reference}: {', '.join(mismatches)}")
            if security_approval and evaluation.decision == "PASS":
                if event["role"].casefold() != "security owner":
                    raise ValueError(f"Approval was not made by the Security Owner: {reference}")
                owner = re.search(r"Security Owner\s+(.+?)\s+must", criterion, re.I)
                if owner and event["actor"].casefold() != owner.group(1).strip().casefold():
                    raise ValueError(f"Approval actor does not match the named Security Owner: {reference}")
        citation = f"{key} comment #{index}"
        if event.get("jira_comment_id"):
            citation += f" (Jira comment ID {event['jira_comment_id']})"
        normalized.append(citation)
    evaluation.evidence_refs = list(dict.fromkeys(normalized))
