import argparse
import sys

from app.agent.graph import run_assessment_agent
from app.config import get_settings
from app.db import save_assessment_history
from app.reports.generator import save_report_artifacts


def main() -> None:
    try:
        cfg = get_settings()
    except Exception as exc:
        print(f"Configuration error: {exc}", file=sys.stderr)
        raise SystemExit(2) from exc

    parser = argparse.ArgumentParser(
        description="Run Jira Release Evidence Agent assessment."
    )
    parser.add_argument("--project", default=cfg.jira_project_key, help="Jira project key")
    parser.add_argument("--scope", default=cfg.dataset_label, help="Dataset scope label")
    parser.add_argument("--release", default=cfg.target_release, help="Target release")
    parser.add_argument(
        "--max-steps",
        type=int,
        default=10,
        choices=range(3, 31),
        metavar="3-30",
        help="Maximum model/tool rounds per requirement and attempt (default: 10)",
    )
    args = parser.parse_args()

    try:
        report = run_assessment_agent(
            project_key=args.project,
            dataset_scope=args.scope,
            target_release=args.release,
            settings=cfg,
            max_steps=args.max_steps,
        )
        md_path, trace_path = save_report_artifacts(report, cfg.reports_dir)
        save_assessment_history(report, cfg.sqlite_path)
    except Exception as exc:
        print(f"Assessment failed: {type(exc).__name__}: {exc}", file=sys.stderr)
        raise SystemExit(1) from exc

    print(f"Overall Decision: {report.overall_decision}")
    print(f"Execution Time:   {report.execution_time_seconds:.2f}s")
    if report.token_usage:
        print(f"Token Usage:      {report.token_usage.total_tokens} total")
    print(f"Report saved to:  {md_path}")
    print(f"Trace saved to:   {trace_path}")
    print(f"JSON saved to:    {cfg.reports_dir / 'release_readiness_report.json'}")
    if report.investigation_errors:
        print("Investigation incomplete. Review the report errors before submission.", file=sys.stderr)
        raise SystemExit(1)


if __name__ == "__main__":
    main()
