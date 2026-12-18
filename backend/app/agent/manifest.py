import json
import re
from dataclasses import dataclass
from typing import Any

from app.jira.jira_tools import JiraToolset
from app.services.evidence_validator import TargetSpec


@dataclass
class ManifestRequirement:
    requirement_id: str
    jira_key: str
    summary: str
    mandatory: bool
    description: str
    evidence_keys: list[str]


def _target(description: str) -> TargetSpec:
    match = re.search(r"^Target:\s*(\{[^\n]+\})", description, re.MULTILINE)
    if not match:
        raise ValueError("Jira record lacks a target build specification")
    return TargetSpec.model_validate(json.loads(match.group(1)))


def _declared_links(issue: dict[str, Any], tools: JiraToolset) -> list[dict[str, Any]]:
    """Follow source-declared relationships and verify their Jira links exist."""
    match = re.search(r"^Linked Source IDs:\s*([^\n]+)", issue["description"], re.MULTILINE)
    if match is None:
        raise ValueError(f"Missing source relationships on {issue['jira_key']}")
    source_ids = [] if match.group(1).strip() == "None" else [v.strip() for v in match.group(1).split(",")]
    if not source_ids:
        return []
    linked = {}
    for link in issue["linked_issues"]:
        raw = tools.issues[link["jira_key"]]
        summary = raw.get("fields", {}).get("summary", "")
        source = re.match(r"^\[([^\]]+)\]", summary)
        if source:
            linked[source.group(1)] = link["jira_key"]
    missing = set(source_ids) - linked.keys()
    if missing:
        raise ValueError(f"Missing Jira relationships on {issue['jira_key']}: {sorted(missing)}")
    return [tools.get_issue(linked[sid]) for sid in source_ids]


def _evidence_keys(issue: dict[str, Any], tools: JiraToolset) -> list[str]:
    visited = {issue["jira_key"]}
    pending = _declared_links(issue, tools)
    evidence_keys = []
    while pending:
        record = pending.pop(0)
        key = record["jira_key"]
        if key in visited:
            continue
        visited.add(key)
        if "rr-manifest" in record["labels"] or "rr-requirement" in record["labels"]:
            continue
        evidence_keys.append(key)
        if len(evidence_keys) > 100:
            raise ValueError(f"Evidence graph exceeds 100 records for {issue['jira_key']}")
        pending.extend(_declared_links(record, tools))
    return evidence_keys


def discover_manifest(tools: JiraToolset, release: str) -> tuple[TargetSpec, str, list[ManifestRequirement]]:
    matches = []
    for item in tools.search_issues('labels = "rr-manifest"', max_results=100)["issues"]:
        manifest = tools.get_issue(item["jira_key"])
        target = _target(manifest["description"])
        if target.release.casefold() == release.casefold():
            matches.append((target, manifest))
    if len(matches) != 1:
        raise ValueError(f"Expected one scoped Jira manifest for {release}, found {len(matches)}")
    target, manifest = matches[0]
    requirements = []
    seen = set()
    for issue in _declared_links(manifest, tools):
        if "rr-requirement" not in issue["labels"]:
            raise ValueError(f"Manifest link {issue['jira_key']} is not a requirement")
        if _target(issue["description"]) != target:
            raise ValueError(f"Requirement target differs from manifest: {issue['jira_key']}")
        identifier = re.search(r"^Requirement ID:\s*(\S+)", issue["description"], re.MULTILINE)
        mandatory = re.search(r"^Mandatory:\s*(yes|no)\s*$", issue["description"], re.MULTILINE | re.IGNORECASE)
        if not identifier or not mandatory or identifier.group(1) in seen:
            raise ValueError(f"Missing or duplicate requirement metadata: {issue['jira_key']}")
        req_id = identifier.group(1)
        if req_id != issue["source_id"]:
            raise ValueError(f"Requirement ID differs from source ID: {issue['jira_key']}")
        seen.add(req_id)
        requirements.append(ManifestRequirement(
            requirement_id=req_id,
            jira_key=issue["jira_key"],
            summary=re.sub(r"^\[[^\]]+\]\s*", "", issue["summary"]),
            mandatory=mandatory.group(1).lower() == "yes",
            description=issue["description"],
            evidence_keys=_evidence_keys(issue, tools),
        ))
    if not requirements or not any(r.mandatory for r in requirements):
        raise ValueError("The target manifest contains no mandatory requirements")
    return target, manifest["description"], sorted(requirements, key=lambda req: req.requirement_id)
