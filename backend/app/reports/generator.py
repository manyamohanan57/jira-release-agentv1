import json
from pathlib import Path

from app.services.evidence_validator import ReleaseReport


def render_markdown_report(report: ReleaseReport) -> str:
    lines = [
        "# Release Readiness Report",
        "",
        f"- **Project:** `{report.project_key}`",
        f"- **Dataset Scope:** `{report.dataset_scope}`",
        f"- **Target Release:** `{report.target_release}`",
        f"- **Overall Decision:** **{report.overall_decision}**",
        f"- **Execution Time:** {report.execution_time_seconds:.2f}s",
    ]
    if report.model_provider and report.model_name:
        lines.append(f"- **Model:** {report.model_provider} / `{report.model_name}`")
    lines.append(f"- **Investigation:** {'Incomplete' if report.investigation_errors else 'Complete'}")
    if report.token_usage:
        lines.append(
            f"- **Token Usage:** {report.token_usage.total_tokens} total "
            f"({report.token_usage.input_tokens} input / {report.token_usage.output_tokens} output)"
        )
    if report.investigation_errors:
        lines.extend(["", "## Investigation errors", ""])
        lines.extend(f"- {error}" for error in report.investigation_errors)
    if report.target:
        lines.extend(
            [
                "",
                "## Target Build",
                f"- Release: `{report.target.release}` | Commit: `{report.target.commit}` | "
                f"Service: `{report.target.service}` | Environment: `{report.target.environment}` | "
                f"Prompt: `{report.target.prompt}`",
            ]
        )

    lines.extend(
        [
            "",
            "## Requirement Decisions",
            "",
            "| ID | Jira Key | Summary | Decision | Evidence Refs |",
            "| :--- | :--- | :--- | :--- | :--- |",
        ]
    )
    for req in report.requirements:
        refs = ", ".join(req.evidence_refs) if req.evidence_refs else "None"
        lines.append(
            f"| {req.requirement_id} | {req.jira_key} | {req.summary} | **{req.decision}** | {refs} |"
        )

    lines.extend(["", "## Detailed Explanations", ""])
    for req in report.requirements:
        lines.append(f"### {req.requirement_id} ({req.jira_key}) — {req.summary}: **{req.decision}**")
        lines.append(req.explanation)
        if req.evidence_refs:
            lines.append(f"- **References:** {', '.join(req.evidence_refs)}")
        if req.outstanding_items:
            lines.append(f"- **Outstanding:** {'; '.join(req.outstanding_items)}")
        lines.append("")

    return "\n".join(lines).strip() + "\n"


def save_report_artifacts(report: ReleaseReport, output_dir: Path) -> tuple[Path, Path]:
    output_dir.mkdir(parents=True, exist_ok=True)
    md_path = output_dir / "release_readiness_report.md"
    trace_path = output_dir / "investigation_trace.json"
    json_path = output_dir / "release_readiness_report.json"

    md_path.write_text(render_markdown_report(report), encoding="utf-8")
    trace_path.write_text(
        json.dumps([step.model_dump() for step in report.trace], indent=2),
        encoding="utf-8",
    )
    json_path.write_text(report.model_dump_json(indent=2), encoding="utf-8")
    return md_path, trace_path
