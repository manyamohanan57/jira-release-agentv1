"""
Bulk-transition all existing imported Jira issues to match their recorded_status.
Run once after the initial import that created everything in To Do.
"""
import json
from app.config import DEFAULT_DATASET_PATH, get_settings
from app.jira.client import JiraClient
from app.jira.importer import _extract_source_id


def main() -> None:
    cfg = get_settings(require_model=False)
    client = JiraClient(cfg.jira_url, cfg.jira_email, cfg.jira_api_token)

    # Load dataset to get the desired recorded_status per source_id
    with open(DEFAULT_DATASET_PATH, encoding="utf-8") as f:
        data = json.load(f)
    desired: dict[str, str] = {r["source_id"]: r.get("recorded_status", "To Do")
                                for r in data["records"]}

    # Fetch all imported issues with their CURRENT Jira status
    print("Fetching existing issues from Jira...")
    issues = client.search_jql(
        jql=f'project = "{cfg.jira_project_key}" AND labels = "{cfg.dataset_label}"',
        fields=["summary", "description", "status"],
        max_results=1000,
    )
    print(f"Found {len(issues)} issues to update.")

    transitioned = 0
    already_correct = 0
    skipped = 0

    for idx, issue in enumerate(issues, start=1):
        fields = issue.get("fields", {})
        sid = _extract_source_id(issue)
        if not sid or sid not in desired:
            skipped += 1
            continue

        target_status = desired[sid]
        current_status = fields.get("status", {}).get("name", "To Do")

        if current_status == target_status:
            already_correct += 1
            continue

        try:
            transitions = client.get_issue_transitions(issue["key"])
            transition = next((t for t in transitions if t.get("to", {}).get("name", "").casefold() == target_status.casefold()), None)
            if not transition:
                skipped += 1
                continue
            client.transition_issue(issue["key"], transition["id"])
            transitioned += 1
        except Exception as exc:
            print(f"  Warning: could not transition {issue['key']} ({sid}) -> {target_status}: {exc}")
            skipped += 1

        if idx % 50 == 0:
            print(f"  Progress: {idx}/{len(issues)} | transitioned={transitioned}")

    print(f"\nDone! transitioned={transitioned}  already_correct={already_correct}  skipped={skipped}")


if __name__ == "__main__":
    main()
