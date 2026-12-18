import time
from typing import Any

import requests
from requests.auth import HTTPBasicAuth


def text_to_adf(text: str) -> dict[str, Any]:
    """Convert plain text into Jira Cloud Atlassian Document Format (ADF)."""
    lines = text.split("\n") if text else [""]
    content = []
    for line in lines:
        if line:
            content.append(
                {
                    "type": "paragraph",
                    "content": [{"type": "text", "text": line}],
                }
            )
        else:
            content.append({"type": "paragraph", "content": []})
    return {"type": "doc", "version": 1, "content": content}


def adf_to_text(node: Any) -> str:
    """Extract readable plain text from a Jira Cloud ADF object."""
    if node is None:
        return ""
    if isinstance(node, str):
        return node
    if not isinstance(node, dict):
        return str(node)

    node_type = node.get("type")
    if node_type == "text":
        return node.get("text", "")
    if node_type == "hardBreak":
        return "\n"

    children = node.get("content", [])
    parts = [adf_to_text(child) for child in children]
    joined = "".join(parts)

    if node_type in {"paragraph", "heading", "listItem", "blockquote"}:
        return joined + "\n"
    if node_type == "doc":
        return joined.strip()
    return joined


class JiraClient:
    """Thin Jira Cloud REST API v3 client with retry/backoff."""

    def __init__(self, base_url: str, email: str, api_token: str, timeout: int = 30) -> None:
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout
        self.session = requests.Session()
        self.session.auth = HTTPBasicAuth(email, api_token)
        self.session.headers.update(
            {
                "Accept": "application/json",
                "Content-Type": "application/json",
            }
        )

    def _request(self, method: str, path: str, **kwargs: Any) -> requests.Response:
        url = f"{self.base_url}{path}"
        max_attempts = 5
        for attempt in range(max_attempts):
            resp = self.session.request(method, url, timeout=self.timeout, **kwargs)
            # An uncertain write must be reconciled on the next importer run;
            # retrying a POST after a server error can create duplicate records.
            is_read = method == "GET" or path == "/rest/api/3/search/jql"
            if resp.status_code == 429 or (resp.status_code >= 500 and is_read):
                retry_after = resp.headers.get("Retry-After")
                delay = float(retry_after) if retry_after else min(2.0 ** attempt, 16.0)
                if attempt < max_attempts - 1:
                    time.sleep(delay)
                    continue
            if not resp.ok:
                raise RuntimeError(
                    f"Jira API {method} {path} failed ({resp.status_code}): {resp.text[:500]}"
                )
            return resp
        raise RuntimeError(f"Jira API {method} {path} exceeded max retries")

    def search_jql(
        self,
        jql: str,
        fields: list[str] | None = None,
        max_results: int = 100,
    ) -> list[dict[str, Any]]:
        """Run a JQL query using Jira Cloud's /rest/api/3/search/jql endpoint."""
        issues: list[dict[str, Any]] = []
        next_page_token: str | None = None
        selected_fields = fields or ["summary", "status", "labels", "description", "issuelinks"]

        while True:
            payload: dict[str, Any] = {
                "jql": jql,
                "maxResults": min(max_results, 100),
                "fields": selected_fields,
            }
            if next_page_token:
                payload["nextPageToken"] = next_page_token

            resp = self._request("POST", "/rest/api/3/search/jql", json=payload)
            data = resp.json()
            batch = data.get("issues", [])
            issues.extend(batch)

            next_page_token = data.get("nextPageToken")
            if not next_page_token or len(issues) >= max_results or not batch:
                break

        return issues[:max_results]

    def get_issue(self, issue_key: str) -> dict[str, Any]:
        resp = self._request("GET", f"/rest/api/3/issue/{issue_key}")
        return resp.json()

    def get_comments(
        self, issue_key: str, start_at: int = 0, max_results: int = 100
    ) -> dict[str, Any]:
        resp = self._request(
            "GET",
            f"/rest/api/3/issue/{issue_key}/comment",
            params={"startAt": start_at, "maxResults": max_results},
        )
        return resp.json()

    def get_all_comments(self, issue_key: str) -> list[dict[str, Any]]:
        comments: list[dict[str, Any]] = []
        start_at = 0
        while True:
            data = self.get_comments(issue_key, start_at=start_at, max_results=100)
            batch = data.get("comments", [])
            comments.extend(batch)
            total = data.get("total", len(comments))
            if len(comments) >= total or not batch:
                break
            start_at += len(batch)
        return comments

    def create_issue(self, fields: dict[str, Any]) -> dict[str, Any]:
        resp = self._request("POST", "/rest/api/3/issue", json={"fields": fields})
        return resp.json()

    def transition_issue(self, issue_key: str, transition_id: str) -> None:
        """Move an issue to a new status using its Jira transition ID."""
        self._request(
            "POST",
            f"/rest/api/3/issue/{issue_key}/transitions",
            json={"transition": {"id": transition_id}},
        )

    def get_issue_transitions(self, issue_key: str) -> list[dict[str, Any]]:
        response = self._request("GET", f"/rest/api/3/issue/{issue_key}/transitions")
        return response.json().get("transitions", [])

    def get_issue_status(self, issue_key: str) -> str:
        resp = self._request("GET", f"/rest/api/3/issue/{issue_key}?fields=status")
        return resp.json()["fields"]["status"]["name"]

    def add_comment(self, issue_key: str, body_text: str) -> dict[str, Any]:
        resp = self._request(
            "POST",
            f"/rest/api/3/issue/{issue_key}/comment",
            json={"body": text_to_adf(body_text)},
        )
        return resp.json()

    def get_issue_link_types(self) -> list[dict[str, Any]]:
        resp = self._request("GET", "/rest/api/3/issueLinkType")
        return resp.json().get("issueLinkTypes", [])

    def create_issue_link(
        self, link_type_name: str, inward_key: str, outward_key: str
    ) -> None:
        self._request(
            "POST",
            "/rest/api/3/issueLink",
            json={
                "type": {"name": link_type_name},
                "inwardIssue": {"key": inward_key},
                "outwardIssue": {"key": outward_key},
            },
        )
