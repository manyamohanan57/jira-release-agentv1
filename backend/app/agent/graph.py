import json
import re
import time
from typing import Any, Callable

import requests
from google import genai
from google.genai import types

from app.agent.prompts import SYSTEM_PROMPT
from app.agent.manifest import discover_manifest
from app.config import Settings, get_settings
from app.jira.client import JiraClient
from app.jira.jira_tools import JiraToolset
from app.model_retry import invoke_with_retry, retry_delay
from app.services.decision_engine import compute_overall_decision
from app.services.evidence_validator import (
    ReleaseReport,
    RequirementEvaluation,
    TokenUsage,
    ToolTraceStep,
    validate_citations,
)


def _extract_json(text: str) -> dict[str, Any]:
    cleaned = text.strip()
    fence_match = re.search(r"```(?:json)?\s*(\{.*\})\s*```", cleaned, re.DOTALL)
    if fence_match:
        cleaned = fence_match.group(1)
    start = cleaned.find("{")
    if start < 0:
        raise ValueError("Model response did not contain a JSON object.")

    depth = 0
    in_string = False
    escaped = False
    for index in range(start, len(cleaned)):
        char = cleaned[index]
        if in_string:
            if escaped:
                escaped = False
            elif char == "\\":
                escaped = True
            elif char == '"':
                in_string = False
            continue
        if char == '"':
            in_string = True
        elif char == "{":
            depth += 1
        elif char == "}":
            depth -= 1
            if depth == 0:
                return json.loads(cleaned[start:index + 1])
    raise ValueError("Model response contained an incomplete JSON object.")


MISTRAL_TOOLS_SCHEMA: list[dict[str, Any]] = [
    {
        "type": "function",
        "function": {
            "name": "search_issues",
            "description": "Search Jira issues within the project and dataset_label scope.",
            "parameters": {
                "type": "object",
                "properties": {
                    "jql_filter": {
                        "type": "string",
                        "description": "Optional JQL filter clause, e.g. 'labels = \"rr-manifest\"'.",
                    },
                    "max_results": {
                        "type": "integer",
                        "description": "Maximum issues to return (1-100).",
                    },
                },
                "required": [],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_issue",
            "description": "Get issue description, status, labels, and linked issues for a Jira key.",
            "parameters": {
                "type": "object",
                "properties": {
                    "issue_key": {
                        "type": "string",
                        "description": "Jira issue key, e.g. 'KAN-42'.",
                    }
                },
                "required": ["issue_key"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_issue_comments",
            "description": "Get comments for a Jira key with scenario actor/role/timestamp metadata.",
            "parameters": {
                "type": "object",
                "properties": {
                    "issue_key": {
                        "type": "string",
                        "description": "Jira issue key, e.g. 'KAN-42'.",
                    },
                    "include_chatter": {
                        "type": "boolean",
                        "description": "Whether to include boilerplate chatter comments on long threads.",
                    },
                },
                "required": ["issue_key"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_linked_issues",
            "description": "Get linked Jira evidence tickets within the project and dataset scope.",
            "parameters": {
                "type": "object",
                "properties": {
                    "issue_key": {
                        "type": "string",
                        "description": "Jira issue key, e.g. 'KAN-42'.",
                    }
                },
                "required": ["issue_key"],
            },
        },
    },
]


def _run_openai_compat_loop(
    endpoint_url: str,
    api_key: str,
    model: str,
    provider_name: str,
    user_prompt: str,
    tool_map: dict[str, Callable[..., dict[str, Any]]],
    max_steps: int,
    trace_callback: Callable[[str, dict[str, Any], str], None] | None = None,
) -> tuple[str, int, int, int]:
    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
    }
    messages: list[dict[str, Any]] = [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": user_prompt},
    ]

    input_tokens = 0
    output_tokens = 0
    total_tokens = 0
    final_text: str | None = None
    FORCE_OUTPUT_AT_STEP = max_steps - 1

    for step_idx in range(max_steps):
        # At the force threshold, disable tools and demand the final JSON
        if step_idx >= FORCE_OUTPUT_AT_STEP:
            payload = {
                "model": model,
                "messages": messages + [
                    {
                        "role": "user",
                        "content": (
                            "The tool round limit has been reached. Return the single "
                            "requirement JSON. Explain any incomplete investigation."
                        ),
                    }
                ],
                "temperature": 0.0,
            }
        else:
            payload = {
                "model": model,
                "messages": messages,
                "tools": MISTRAL_TOOLS_SCHEMA,
                "tool_choice": "auto",
                "temperature": 0.0,
            }
        if provider_name.lower() == "groq":
            payload["max_completion_tokens"] = 1536

        print(f"[Agent step {step_idx + 1}/{max_steps}] sending request...", flush=True)
        if trace_callback:
            trace_callback(
                "model_request",
                {"provider": provider_name, "model": model, "step": step_idx + 1},
                "Sent bounded assessment/tool payload",
            )

        resp: requests.Response | None = None
        backoffs = [5.0, 10.0, 15.0, 25.0, 40.0]

        def send_request() -> requests.Response:
            response = requests.post(endpoint_url, headers=headers, json=payload, timeout=120)
            if response.status_code == 429:
                response.raise_for_status()
            return response

        def trace_retry(delay: float) -> None:
            if trace_callback:
                trace_callback("model_rate_limit_retry", {"provider": provider_name, "wait_seconds": delay}, "Provider throttled the model request")

        for attempt in range(len(backoffs) + 1):
            resp = invoke_with_retry(send_request, trace_retry)
            if resp.status_code >= 500:
                if attempt < len(backoffs):
                    delay = min(retry_delay(resp.headers, resp.text, attempt), 40.0) if resp.headers.get("Retry-After") else backoffs[attempt]
                    time.sleep(delay)
                    continue
            break

        assert resp is not None
        if resp.status_code == 401:
            raise RuntimeError(
                f"{provider_name} authentication failed (401): check API key in backend/.env."
            )
        if resp.status_code == 413:
            raise RuntimeError(
                f"{provider_name} request exceeded the model context or TPM limit "
                "(413). Select a model/deployment with a larger context or token limit."
            )
        if not resp.ok:
            raise RuntimeError(
                f"{provider_name} API request failed ({resp.status_code}): {resp.text[:500]}"
            )

        data = resp.json()
        usage = data.get("usage") or {}
        input_tokens += int(usage.get("prompt_tokens", 0) or 0)
        output_tokens += int(usage.get("completion_tokens", 0) or 0)
        total_tokens += int(usage.get("total_tokens", 0) or 0)
        if trace_callback and usage:
            trace_callback("model_usage", {
                "input_tokens": int(usage.get("prompt_tokens", 0) or 0),
                "output_tokens": int(usage.get("completion_tokens", 0) or 0),
                "total_tokens": int(usage.get("total_tokens", 0) or 0),
            }, "Reported model token usage")

        choices = data.get("choices") or []
        if not choices:
            raise RuntimeError(f"{provider_name} returned no choices.")

        message = choices[0].get("message") or {}
        messages.append(message)

        tool_calls = message.get("tool_calls") or []
        if trace_callback:
            if tool_calls:
                trace_callback(
                    "model_response",
                    {"provider": provider_name, "model": model, "step": step_idx + 1},
                    f"Model requested {len(tool_calls)} tool call(s)",
                )
            else:
                trace_callback(
                    "model_response",
                    {"provider": provider_name, "model": model, "step": step_idx + 1},
                    "Model returned final or non-JSON content",
                )
        if not tool_calls:
            final_text = message.get("content") or ""
            # check it looks like JSON
            try:
                _extract_json(final_text)
                print(f"[Agent step {step_idx + 1}] Final JSON received.", flush=True)
                break
            except ValueError:
                # model gave a text response with no tools — treat as final attempt
                print(f"[Agent step {step_idx + 1}] Non-JSON content received, continuing...", flush=True)
                final_text = None
                messages.append({"role": "user", "content": "Continue tool investigation or return the required JSON object."})

        def execute_tool_call(tc: dict[str, Any]) -> tuple[dict[str, Any], str, str]:
            fn_info = tc.get("function") or {}
            fn_name = fn_info.get("name", "")
            raw_args = fn_info.get("arguments", "{}")
            fn = tool_map.get(fn_name)
            try:
                args = json.loads(raw_args) if isinstance(raw_args, str) else dict(raw_args)
            except Exception:
                args = {}

            if fn is None:
                result: dict[str, Any] = {"error": f"Unknown tool: {fn_name}"}
            else:
                try:
                    result = fn(**args)
                except Exception as exc:
                    result = {"error": str(exc)}

            if "error" in result and trace_callback:
                trace_callback("tool_error", {"tool": fn_name, "args": args}, str(result["error"]))
            encoded_result = json.dumps(result)
            return tc, fn_name, encoded_result

        for tc, fn_name, encoded_result in map(execute_tool_call, tool_calls):
            messages.append(
                {
                    "role": "tool",
                    "tool_call_id": tc.get("id", ""),
                    "name": fn_name,
                    "content": encoded_result,
                }
            )

    if not final_text:
        raise RuntimeError(
            f"Agent exceeded max_steps ({max_steps}) without producing a final report."
        )
    return final_text, input_tokens, output_tokens, total_tokens


def _run_gemini_loop(
    cfg: Settings,
    user_prompt: str,
    tool_map: dict[str, Callable[..., dict[str, Any]]],
    max_steps: int,
    trace_callback: Callable[[str, dict[str, Any], str], None] | None = None,
) -> tuple[str, int, int, int]:
    ai_client = genai.Client(
        api_key=cfg.gemini_api_key,
        http_options=types.HttpOptions(timeout=120_000),
    )
    config = types.GenerateContentConfig(
        system_instruction=SYSTEM_PROMPT,
        tools=list(tool_map.values()),
        automatic_function_calling=types.AutomaticFunctionCallingConfig(disable=True),
        temperature=0.0,
    )

    contents: list[Any] = [user_prompt]
    input_tokens = 0
    output_tokens = 0
    total_tokens = 0
    final_text: str | None = None

    for step in range(max_steps):
        if trace_callback:
            trace_callback(
                "model_request",
                {"provider": "Gemini", "model": cfg.gemini_model, "step": step + 1},
                "Sent bounded assessment/tool payload",
            )
        try:
            response = invoke_with_retry(lambda: ai_client.models.generate_content(
                model=cfg.gemini_model,
                contents=contents,
                config=config,
            ))
        except Exception as exc:
            error_text = str(exc).lower()
            if "api_key_invalid" in error_text or "api key not valid" in error_text:
                raise RuntimeError(
                    "Gemini authentication failed: the configured GEMINI_API_KEY is "
                    "invalid or revoked. Replace it in the process environment or "
                    "backend/.env, then restart the assessment."
                ) from exc
            raise RuntimeError(
                f"Gemini model request failed: {type(exc).__name__}: {exc}"
            ) from exc

        usage = getattr(response, "usage_metadata", None)
        if usage:
            input_tokens += getattr(usage, "prompt_token_count", 0) or 0
            output_tokens += getattr(usage, "candidates_token_count", 0) or 0
            total_tokens += getattr(usage, "total_token_count", 0) or 0
            if trace_callback:
                trace_callback("model_usage", {
                    "input_tokens": getattr(usage, "prompt_token_count", 0) or 0,
                    "output_tokens": getattr(usage, "candidates_token_count", 0) or 0,
                    "total_tokens": getattr(usage, "total_token_count", 0) or 0,
                }, "Reported model token usage")

        candidate = response.candidates[0] if response.candidates else None
        if not candidate or not candidate.content:
            raise RuntimeError("Model returned an empty response.")

        contents.append(candidate.content)

        function_calls = getattr(response, "function_calls", None) or []
        if trace_callback:
            trace_callback(
                "model_response",
                {"provider": "Gemini", "model": cfg.gemini_model},
                f"Model requested {len(function_calls)} tool call(s)" if function_calls else "Model returned final content",
            )
        if not function_calls:
            final_text = response.text
            break

        response_parts = []
        for fc in function_calls:
            fn = tool_map.get(fc.name)
            args = dict(fc.args) if fc.args else {}
            if fn is None:
                result: dict[str, Any] = {"error": f"Unknown tool: {fc.name}"}
            else:
                try:
                    result = fn(**args)
                except Exception as exc:
                    result = {"error": str(exc)}

            if "error" in result and trace_callback:
                trace_callback("tool_error", {"tool": fc.name, "args": args}, str(result["error"]))
            response_parts.append(
                types.Part.from_function_response(name=fc.name, response=result)
            )

        contents.append(types.Content(role="user", parts=response_parts))

    if not final_text:
        raise RuntimeError(
            f"Agent exceeded max_steps ({max_steps}) without producing a final report."
        )
    return final_text, input_tokens, output_tokens, total_tokens


def run_assessment_agent(
    project_key: str | None = None,
    dataset_scope: str | None = None,
    target_release: str | None = None,
    settings: Settings | None = None,
    max_steps: int = 10,
) -> ReleaseReport:
    """Run the bounded tool-calling agent (Groq, Mistral, or Gemini) against Jira Cloud."""
    cfg = settings or get_settings()
    proj = (project_key or cfg.jira_project_key).strip().upper()
    scope = (dataset_scope or cfg.dataset_label).strip()
    rel = (target_release or cfg.target_release).strip()
    if not re.fullmatch(r"[A-Z][A-Z0-9_]*", proj) or not re.fullmatch(r"[\w.-]+", scope) or not rel:
        raise ValueError("Invalid project key, dataset label, or target release")
    if not 3 <= max_steps <= 30:
        raise ValueError("max_steps must be between 3 and 30 per requirement")

    start_time = time.perf_counter()
    jira_client = JiraClient(cfg.jira_url, cfg.jira_email, cfg.jira_api_token)
    toolset = JiraToolset(jira_client, project_key=proj, dataset_label=scope)

    target, manifest, requirements = discover_manifest(toolset, rel)
    results: list[RequirementEvaluation] = []
    errors: list[str] = []
    in_tok = out_tok = tot_tok = 0
    usage_seen = False
    provider = cfg.llm_provider
    model_name = {"groq": cfg.groq_model, "mistral": cfg.mistral_model, "gemini": cfg.gemini_model}[provider]

    for requirement in requirements:
        allowed_keys = {requirement.jira_key, *requirement.evidence_keys}
        retrieved_comments: dict[str, list[dict[str, Any]]] = {}

        def require_linked_key(issue_key: str) -> str:
            key = issue_key.strip().upper()
            if key not in allowed_keys:
                raise ValueError(f"{key} is outside this requirement's linked evidence")
            return key

        def search_issues(jql_filter: str = "", max_results: int = 50) -> dict[str, Any]:
            """Search Jira and return only records linked to the assigned requirement."""
            found = toolset.search_issues(jql_filter, max_results)
            issues = [item for item in found["issues"] if item["jira_key"] in allowed_keys]
            return {"count": len(issues), "issues": issues}

        def get_issue(issue_key: str) -> dict[str, Any]:
            """Read the description and linked issues of an allowed Jira ticket."""
            result = toolset.get_issue(require_linked_key(issue_key))
            return {**result, "linked_issues": [item for item in result["linked_issues"] if item["jira_key"] in allowed_keys]}

        def get_issue_comments(issue_key: str, include_chatter: bool = True) -> dict[str, Any]:
            """Read the complete recorded event thread for a linked Jira ticket."""
            key = require_linked_key(issue_key)
            result = toolset.get_issue_comments(key, include_chatter)
            retrieved_comments[key] = result["comments"]
            return result

        def get_linked_issues(issue_key: str) -> dict[str, Any]:
            """Return in-scope linked issue keys for further investigation."""
            result = toolset.get_linked_issues(require_linked_key(issue_key))
            return {**result, "linked_issues": [item for item in result["linked_issues"] if item["jira_key"] in allowed_keys]}

        tool_map = {
            "search_issues": search_issues,
            "get_issue": get_issue,
            "get_issue_comments": get_issue_comments,
            "get_linked_issues": get_linked_issues,
        }
        prompt = (
            f"Jira project: {proj}; dataset label: {scope}\n"
            f"Target: {target.model_dump_json()}\nManifest rules from Jira:\n{manifest}\n"
            f"Requirement: {requirement.requirement_id}, key {requirement.jira_key}, "
            f"title {requirement.summary}, mandatory={requirement.mandatory}\n"
            f"Requirement record from Jira:\n{requirement.description}\n"
            f"Linked evidence and dependencies: {', '.join(requirement.evidence_keys)}.\n"
            "Use tools to read the complete comments of the requirement and ALL listed linked records. "
            "Investigate their descriptions and links as needed. Return only this requirement's decision."
        )

        def trace(name: str, args: dict[str, Any], summary: str) -> None:
            nonlocal in_tok, out_tok, tot_tok, usage_seen
            if name == "model_usage":
                usage_seen = True
                in_tok += args["input_tokens"]
                out_tok += args["output_tokens"]
                tot_tok += args["total_tokens"]
            toolset.record_trace(name, {"requirement_id": requirement.requirement_id, **args}, summary)

        previous_error = ""
        for attempt in range(2):
            try:
                retrieved_comments.clear()
                current_prompt = prompt if not previous_error else f"{prompt}\nPrevious attempt failed validation: {previous_error}. Reinvestigate and correct it."
                trace("requirement_start", {"attempt": attempt + 1}, "Starting requirement investigation")
                if provider == "gemini":
                    final_text, _, _, _ = _run_gemini_loop(cfg, current_prompt, tool_map, max_steps, trace)
                else:
                    endpoint, api_key = {
                        "groq": ("https://api.groq.com/openai/v1/chat/completions", cfg.groq_api_key),
                        "mistral": ("https://api.mistral.ai/v1/chat/completions", cfg.mistral_api_key),
                    }[provider]
                    final_text, _, _, _ = _run_openai_compat_loop(
                        endpoint, api_key, model_name, provider, current_prompt, tool_map, max_steps, trace,
                    )
                parsed = RequirementEvaluation.model_validate(_extract_json(final_text))
                if parsed.requirement_id != requirement.requirement_id or parsed.jira_key.upper() != requirement.jira_key:
                    raise ValueError("Model output does not identify the assigned requirement")
                missing = allowed_keys - retrieved_comments.keys()
                if missing:
                    raise ValueError(f"Comments were not investigated for {', '.join(sorted(missing))}")
                parsed.jira_key = requirement.jira_key
                parsed.summary = requirement.summary
                parsed.mandatory = requirement.mandatory
                validate_citations(parsed, target, retrieved_comments, allowed_keys, requirement.description)
                if not parsed.explanation.strip():
                    raise ValueError("Model output lacks a decision explanation")
                if parsed.decision == "INSUFFICIENT_EVIDENCE" and not parsed.outstanding_items:
                    raise ValueError("Insufficient evidence needs an outstanding verification item")
                results.append(parsed)
                trace("requirement_validated", {"decision": parsed.decision}, "Coverage and citations validated")
                break
            except Exception as exc:
                previous_error = f"{type(exc).__name__}: {exc}"
                trace("requirement_error", {"attempt": attempt + 1}, previous_error)
                if "authentication failed" in previous_error.lower():
                    raise
        else:
            errors.append(f"{requirement.requirement_id}: {previous_error}")
            results.append(RequirementEvaluation(
                requirement_id=requirement.requirement_id,
                jira_key=requirement.jira_key,
                summary=requirement.summary,
                mandatory=requirement.mandatory,
                decision="INSUFFICIENT_EVIDENCE",
                explanation="The investigation could not produce a validated decision.",
                outstanding_items=[previous_error],
            ))

    overall = compute_overall_decision(results)
    elapsed = round(time.perf_counter() - start_time, 2)

    return ReleaseReport(
        project_key=proj,
        dataset_scope=scope,
        target_release=target.release,
        target=target,
        overall_decision=overall,
        requirements=results,
        trace=[ToolTraceStep(**step) for step in toolset.trace],
        execution_time_seconds=elapsed,
        token_usage=TokenUsage(
            input_tokens=in_tok,
            output_tokens=out_tok,
            total_tokens=tot_tok,
        ) if usage_seen else None,
        model_provider=provider,
        model_name=model_name,
        investigation_errors=errors,
    )
