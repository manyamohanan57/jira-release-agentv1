import json
import re
from collections import Counter
from pathlib import Path
from typing import Any

from app.config import DEFAULT_DATASET_PATH, Settings, get_settings
from app.jira.client import JiraClient, adf_to_text, text_to_adf

SOURCE_ID_SUMMARY_RE = re.compile(r"^\[([A-Z0-9-]+)\]\s+")

SOURCE_ID_DESC_RE = re.compile(r"^Source ID:\s*([A-Z0-9-]+)", re.MULTILINE)


def _extract_source_id(issue: dict[str, Any]) -> str | None:
    fields = issue.get("fields", {})
    summary = fields.get("summary", "")
    match = SOURCE_ID_SUMMARY_RE.match(summary)
    if match:
        return match.group(1)
    desc = adf_to_text(fields.get("description"))
    match = SOURCE_ID_DESC_RE.search(desc)
    return match.group(1) if match else None


def _build_description(record: dict[str, Any]) -> str:
    links = record.get("links", [])
    links_str = ", ".join(links) if links else "None"
    header = "\n".join(
        [
            f"Source ID: {record['source_id']}",
            f"Kind: {record.get('kind', '')}",
            f"Release: {record.get('release', '')}",
            f"Recorded Status: {record.get('recorded_status', '')}",
            f"Linked Source IDs: {links_str}",
            "---",
        ]
    )
    return f"{header}\n{record.get('description', '')}".strip()


def _pick_link_type(client: JiraClient) -> str:
    link_types = client.get_issue_link_types()
    names = [lt.get("name", "") for lt in link_types]
    for preferred in ("Relates", "Blocks"):
        if preferred in names:
            return preferred
    if names:
        return names[0]
    raise RuntimeError("No Jira issue link types found in this Jira site.")


def import_dataset(
    dataset_path: Path = DEFAULT_DATASET_PATH,
    settings: Settings | None = None,
    limit: int | None = None,
) -> dict[str, Any]:
    """Idempotently import dataset.json records, comments, and links into Jira Cloud."""
    cfg = settings or get_settings(require_model=False)
    client = JiraClient(cfg.jira_url, cfg.jira_email, cfg.jira_api_token)

    with open(dataset_path, "r", encoding="utf-8") as f:
        data = json.load(f)

    dataset_label = data.get("dataset_label", cfg.dataset_label)
    records: list[dict[str, Any]] = data["records"]
    if limit is not None:
        records = records[:limit]

    # Discover already-imported issues in this project + scope
    existing_issues = client.search_jql(
        jql=f'project = "{cfg.jira_project_key}" AND labels = "{dataset_label}"',
        fields=["summary", "description", "issuelinks", "labels"],
        max_results=1000,
    )
    source_to_key: dict[str, str] = {}
    existing_links_by_key: dict[str, set[str]] = {}
    for issue in existing_issues:
        sid = _extract_source_id(issue)
        if sid:
            key = issue["key"]
            if sid in source_to_key:
                raise RuntimeError(f"Duplicate source ID {sid}: {source_to_key[sid]} and {key}")
            source_to_key[sid] = key
            linked_keys: set[str] = set()
            for link in issue.get("fields", {}).get("issuelinks", []):
                if "outwardIssue" in link:
                    linked_keys.add(link["outwardIssue"]["key"])
                if "inwardIssue" in link:
                    linked_keys.add(link["inwardIssue"]["key"])
            existing_links_by_key[key] = linked_keys

    created_count = 0
    reused_count = 0
    comments_added = 0

    for idx, record in enumerate(records, start=1):
        sid = record["source_id"]
        kind = record.get("kind", "work")
        labels = [dataset_label, f"rr-{kind}"]
        summary = f"[{sid}] {record['summary']}"[:255]

        if sid in source_to_key:
            jira_key = source_to_key[sid]
            reused_count += 1
        else:
            created = client.create_issue(
                {
                    "project": {"key": cfg.jira_project_key},
                    "issuetype": {"name": "Task"},
                    "summary": summary,
                    "description": text_to_adf(_build_description(record)),
                    "labels": labels,
                }
            )
            jira_key = created["key"]
            source_to_key[sid] = jira_key
            existing_links_by_key[jira_key] = set()
            created_count += 1

            # Native transitions vary by the dedicated project's workflow. The
            # fictional status is always preserved in the record description.
            recorded_status = record.get("recorded_status", "To Do")
            if recorded_status != "To Do":
                try:
                    transitions = client.get_issue_transitions(jira_key)
                    transition = next((t for t in transitions if t.get("to", {}).get("name", "").casefold() == recorded_status.casefold()), None)
                    if transition:
                        client.transition_issue(jira_key, transition["id"])
                    else:
                        print(f"[Import warning] No transition to {recorded_status} for {jira_key}")
                except Exception as exc:
                    print(f"[Import warning] Native status transition failed for {jira_key}: {exc}")

        # Idempotent comment import
        target_comments: list[str] = record.get("comments", [])
        existing_comments = Counter(
            adf_to_text(comment.get("body")).strip()
            for comment in client.get_all_comments(jira_key)
        )
        for comment_text in target_comments:
            normalized = comment_text.strip()
            if existing_comments[normalized]:
                existing_comments[normalized] -= 1
            else:
                client.add_comment(jira_key, comment_text)
                comments_added += 1

        if idx % 25 == 0 or idx == len(records):
            print(
                f"[Import Pass 1] {idx}/{len(records)} processed "
                f"(created={created_count}, reused={reused_count}, comments_added={comments_added})"
            )

    # Pass 2: Issue links
    link_type = _pick_link_type(client)
    links_created = 0
    for record in records:
        sid = record["source_id"]
        from_key = source_to_key.get(sid)
        if not from_key:
            continue
        for target_sid in record.get("links", []):
            to_key = source_to_key.get(target_sid)
            if not to_key:
                continue
            if to_key in existing_links_by_key.get(from_key, set()):
                continue
            client.create_issue_link(link_type, inward_key=from_key, outward_key=to_key)
            existing_links_by_key.setdefault(from_key, set()).add(to_key)
            existing_links_by_key.setdefault(to_key, set()).add(from_key)
            links_created += 1

    print(f"[Import Pass 2] links_created={links_created} (type={link_type})")
    return {
        "project_key": cfg.jira_project_key,
        "dataset_label": dataset_label,
        "total_records": len(records),
        "created_issues": created_count,
        "reused_issues": reused_count,
        "comments_added": comments_added,
        "links_created": links_created,
    }


def verify_dataset(
    dataset_path: Path = DEFAULT_DATASET_PATH,
    settings: Settings | None = None,
) -> dict[str, Any]:
    """Read-only reconciliation of the scoped Jira import against its source file."""
    cfg = settings or get_settings(require_model=False)
    with open(dataset_path, encoding="utf-8") as file:
        data = json.load(file)
    records = data["records"]
    label = data["dataset_label"]
    client = JiraClient(cfg.jira_url, cfg.jira_email, cfg.jira_api_token)
    issues = client.search_jql(
        f'project = "{cfg.jira_project_key}" AND labels = "{label}"',
        fields=["summary", "description", "issuelinks", "labels"],
        max_results=10000,
    )
    by_source: dict[str, dict[str, Any]] = {}
    problems: list[str] = []
    for issue in issues:
        sid = _extract_source_id(issue)
        if not sid or sid in by_source:
            problems.append(f"Missing or duplicate source ID on {issue['key']}")
            continue
        by_source[sid] = issue
    expected_ids = {record["source_id"] for record in records}
    for sid in sorted(by_source.keys() - expected_ids):
        problems.append(f"Unexpected scoped source ID: {sid}")
    verified_comments = 0
    verified_links = 0
    for record in records:
        sid = record["source_id"]
        issue = by_source.get(sid)
        if issue is None:
            problems.append(f"Missing source ID: {sid}")
            continue
        fields = issue["fields"]
        if adf_to_text(fields.get("description")).strip() != _build_description(record):
            problems.append(f"Description differs: {sid}")
        if f"rr-{record['kind']}" not in fields.get("labels", []):
            problems.append(f"Kind label missing: {sid}")
        expected = Counter(comment.strip() for comment in record.get("comments", []))
        observed = Counter(adf_to_text(c.get("body")).strip() for c in client.get_all_comments(issue["key"]))
        verified_comments += sum((expected & observed).values())
        if expected != observed:
            problems.append(f"Comment content/count differs: {sid}")
        linked_keys = {
            link[direction]["key"]
            for link in fields.get("issuelinks", [])
            for direction in ("inwardIssue", "outwardIssue")
            if direction in link
        }
        for related_sid in record.get("links", []):
            related = by_source.get(related_sid)
            if related and related["key"] in linked_keys:
                verified_links += 1
            else:
                problems.append(f"Missing relationship: {sid} -> {related_sid}")
    return {
        "project_key": cfg.jira_project_key,
        "dataset_label": label,
        "expected_records": len(records),
        "verified_records": len(expected_ids & by_source.keys()),
        "expected_comments": sum(len(r.get("comments", [])) for r in records),
        "verified_comments": verified_comments,
        "expected_relationships": sum(len(r.get("links", [])) for r in records),
        "verified_relationships": verified_links,
        "verified": not problems,
        "problems": problems,
    }
