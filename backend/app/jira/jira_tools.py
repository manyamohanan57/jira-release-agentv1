import re
from datetime import datetime, timezone
from typing import Any

from app.jira.client import JiraClient, adf_to_text

SOURCE_ID_SUMMARY_RE = re.compile(r"^\[([A-Z0-9-]+)\]\s+")
RECORDED_EVENT_RE = re.compile(
    r"^Recorded event\s+([^\s|]+)\s*\|\s*actor\s+([^|]+?)\s*\|\s*role\s+([^\n]+)\n?(.*)$",
    re.DOTALL,
)
SUBSTANTIVE_KEYWORDS = (
    "pass",
    "fail",
    "aborted",
    "supersedes",
    "approved",
    "defect",
    "reopening",
    "open",
    "p95",
    "cost",
    "accuracy",
    "waived",
    "eval-",
    "redact-",
    "parse-",
    "iso-",
    "stream-",
    "hnd-",
    "reg-",
    "perf-",
    "cost-",
    "rb-",
    "kbd-",
)


def _extract_source_id(summary: str, description: str) -> str | None:
    m = SOURCE_ID_SUMMARY_RE.match(summary or "")
    if m:
        return m.group(1)
    for line in (description or "").splitlines():
        if line.startswith("Source ID:"):
            return line.split(":", 1)[1].strip()
    return None


def _parse_comment(raw: dict[str, Any], index: int) -> dict[str, Any]:
    text = adf_to_text(raw.get("body"))
    m = RECORDED_EVENT_RE.match(text.strip())
    if m:
        return {
            "comment_index": index,
            "jira_comment_id": raw.get("id"),
            "recorded_timestamp": m.group(1).strip(),
            "actor": m.group(2).strip(),
            "role": m.group(3).strip(),
            "body": m.group(4).strip(),
        }
    return {
        "comment_index": index,
        "jira_comment_id": raw.get("id"),
        "recorded_timestamp": None,
        "actor": None,
        "role": None,
        "body": text.strip(),
    }


def _is_substantive(comment: dict[str, Any]) -> bool:
    body_lower = (comment.get("body") or "").lower()
    return any(kw in body_lower for kw in SUBSTANTIVE_KEYWORDS)


class JiraToolset:
    """Scoped, read-only Jira tools for the release-readiness agent."""

    def __init__(
        self,
        client: JiraClient,
        project_key: str,
        dataset_label: str,
    ) -> None:
        self.client = client
        self.project_key = project_key
        self.dataset_label = dataset_label
        self.trace: list[dict[str, Any]] = []
        self.issues: dict[str, dict[str, Any]] = {}
        self.comments: dict[str, list[dict[str, Any]]] = {}

    def _scoped_issue(self, issue_key: str) -> dict[str, Any]:
        key = issue_key.strip().upper()
        if not re.fullmatch(r"[A-Z][A-Z0-9_]*-\d+", key):
            raise ValueError("Invalid Jira issue key")
        if key not in self.issues:
            issue = self.client.get_issue(key)
            if not self._in_scope(issue):
                raise ValueError(f"Issue {key} is outside project/dataset scope.")
            self.issues[key] = issue
        return self.issues[key]

    def _in_scope(self, issue: dict[str, Any]) -> bool:
        fields = issue.get("fields", {})
        return (fields.get("project", {}).get("key") == self.project_key
                and self.dataset_label in fields.get("labels", []))

    def _record_trace(self, tool_name: str, args: dict[str, Any], summary: str) -> None:
        self.trace.append(
            {
                "step": len(self.trace) + 1,
                "tool_name": tool_name,
                "args": args,
                "result_summary": summary,
                "timestamp": datetime.now(timezone.utc).isoformat(),
            }
        )

    def record_trace(self, tool_name: str, args: dict[str, Any], summary: str) -> None:
        """Record model or infrastructure actions in the shared investigation trace."""
        self._record_trace(tool_name, args, summary)

    def search_issues(self, jql_filter: str = "", max_results: int = 50) -> dict[str, Any]:
        """Search Jira issues strictly within the configured project and dataset_label scope."""
        scoped_jql = f'project = "{self.project_key}" AND labels = "{self.dataset_label}"'
        if jql_filter.strip():
            scoped_jql = f"{scoped_jql} AND ({jql_filter.strip()})"

        bounded = max(1, min(max_results, 100))
        issues = self.client.search_jql(
            jql=scoped_jql,
            fields=["summary", "status", "labels", "description", "project"],
            max_results=bounded,
        )
        results = []
        for issue in issues:
            if not self._in_scope(issue):
                continue
            fields = issue.get("fields", {})
            desc = adf_to_text(fields.get("description"))
            results.append(
                {
                    "jira_key": issue["key"],
                    "source_id": _extract_source_id(fields.get("summary", ""), desc),
                    "summary": fields.get("summary", ""),
                    "jira_status": fields.get("status", {}).get("name"),
                    "labels": fields.get("labels", []),
                }
            )
        self._record_trace(
            "search_issues",
            {"jql_filter": jql_filter, "max_results": bounded},
            f"Returned {len(results)} issues",
        )
        return {"count": len(results), "issues": results}

    def get_issue(self, issue_key: str) -> dict[str, Any]:
        """Get full details and linked issues for a Jira issue within dataset scope."""
        issue = self._scoped_issue(issue_key)
        fields = issue.get("fields", {})
        labels = fields.get("labels", [])
        project = fields.get("project", {}).get("key")
        if project != self.project_key or self.dataset_label not in labels:
            self._record_trace(
                "get_issue",
                {"issue_key": issue_key},
                "Rejected: out of project/dataset scope",
            )
            return {"error": f"Issue {issue_key} is outside project/dataset scope."}

        desc = adf_to_text(fields.get("description"))
        links = []
        for link in fields.get("issuelinks", []):
            link_type = link.get("type", {}).get("name", "Relates")
            if "outwardIssue" in link:
                target = link["outwardIssue"]
                links.append(
                    {
                        "direction": "outward",
                        "link_type": link_type,
                        "jira_key": target["key"],
                        "summary": target.get("fields", {}).get("summary", ""),
                        "jira_status": target.get("fields", {}).get("status", {}).get("name"),
                    }
                )
            if "inwardIssue" in link:
                target = link["inwardIssue"]
                links.append(
                    {
                        "direction": "inward",
                        "link_type": link_type,
                        "jira_key": target["key"],
                        "summary": target.get("fields", {}).get("summary", ""),
                        "jira_status": target.get("fields", {}).get("status", {}).get("name"),
                    }
                )

        # Linked keys from other projects/imports are not exposed to the model.
        scoped_links = []
        for link in links:
            try:
                self._scoped_issue(link["jira_key"])
            except ValueError:
                continue
            scoped_links.append(link)
        links = scoped_links
        result = {
            "jira_key": issue["key"],
            "source_id": _extract_source_id(fields.get("summary", ""), desc),
            "summary": fields.get("summary", ""),
            "jira_status": fields.get("status", {}).get("name"),
            "labels": labels,
            "description": desc,
            "linked_issues": links,
        }
        self._record_trace(
            "get_issue",
            {"issue_key": issue_key},
            f"Fetched {result['source_id'] or issue['key']} with {len(links)} links",
        )
        return result

    def get_issue_comments(
        self, issue_key: str, include_chatter: bool = False
    ) -> dict[str, Any]:
        """Get comments for a Jira issue, preserving recorded actor/role/timestamp metadata."""
        issue = self._scoped_issue(issue_key)
        fields = issue.get("fields", {})
        labels = fields.get("labels", [])
        project = fields.get("project", {}).get("key")
        if project != self.project_key or self.dataset_label not in labels:
            self._record_trace(
                "get_issue_comments",
                {"issue_key": issue_key, "include_chatter": include_chatter},
                "Rejected: out of project/dataset scope",
            )
            return {"error": f"Issue {issue_key} is outside project/dataset scope."}

        key = issue["key"]
        if key not in self.comments:
            raw_comments = self.client.get_all_comments(key)
            self.comments[key] = [_parse_comment(c, idx + 1) for idx, c in enumerate(raw_comments)]
        parsed = self.comments[key]
        # The supplied threads are bounded (at most 64 comments). Keep all
        # recorded events, since keyword filtering can hide contradictory evidence.
        selected = parsed

        self._record_trace(
            "get_issue_comments",
            {"issue_key": issue_key, "include_chatter": include_chatter},
            f"Returned {len(selected)}/{len(parsed)} comments for {issue_key}",
        )
        return {
            "jira_key": issue_key.strip(),
            "total_comments": len(parsed),
            "returned_comments": len(selected),
            "comments": selected,
        }

    def get_linked_issues(self, issue_key: str) -> dict[str, Any]:
        """Return linked Jira issue keys and descriptions for further scoped validation."""
        issue = self._scoped_issue(issue_key)
        fields = issue.get("fields", {})
        labels = fields.get("labels", [])
        project = fields.get("project", {}).get("key")
        if project != self.project_key or self.dataset_label not in labels:
            self._record_trace(
                "get_linked_issues",
                {"issue_key": issue_key},
                "Rejected: out of project/dataset scope",
            )
            return {"error": f"Issue {issue_key} is outside project/dataset scope."}

        linked: list[dict[str, Any]] = []
        for link in fields.get("issuelinks", []):
            link_type = link.get("type", {}).get("name", "Relates")
            for direction in ("outwardIssue", "inwardIssue"):
                target = link.get(direction)
                if not target:
                    continue
                try:
                    self._scoped_issue(target["key"])
                except ValueError:
                    continue
                target_fields = target.get("fields", {}) or {}
                linked.append(
                    {
                        "link_type": link_type,
                        "direction": "outward" if direction == "outwardIssue" else "inward",
                        "jira_key": target["key"],
                        "summary": target_fields.get("summary", ""),
                        "jira_status": target_fields.get("status", {}).get("name"),
                    }
                )

        self._record_trace(
            "get_linked_issues",
            {"issue_key": issue_key},
            f"Returned {len(linked)} linked issues for {issue_key}",
        )
        return {"jira_key": issue_key.strip(), "linked_issues": linked}
