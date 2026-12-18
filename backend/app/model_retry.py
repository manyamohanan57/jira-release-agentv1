"""Bounded retries for temporary provider throttling."""

import logging
import re
import time
from typing import Any, Callable, TypeVar


T = TypeVar("T")
logger = logging.getLogger(__name__)
MAX_ATTEMPTS = 5
MAX_TOTAL_WAIT_SECONDS = 120.0


def is_rate_limit(error: Exception) -> bool:
    response = getattr(error, "response", None)
    code = getattr(error, "status_code", getattr(response, "status_code", None))
    if code is None:
        code = getattr(error, "code", None)
    return code == 429 or str(code) == "429" or "resource_exhausted" in str(error).lower()


def retry_delay(headers: Any, message: str, attempt: int) -> float:
    """Use Groq's Retry-After header, or the provider's decimal-second hint."""
    header = headers.get("retry-after") if headers is not None else None
    try:
        if header is not None:
            return max(0.0, float(header)) + 0.5
    except (TypeError, ValueError):
        pass

    match = re.search(r"try again in\s+(\d+(?:\.\d+)?)\s*(ms|s|m|h)\b", message, re.I)
    if match:
        multiplier = {"ms": 0.001, "s": 1, "m": 60, "h": 3600}[match.group(2).lower()]
        return float(match.group(1)) * multiplier + 0.5

    return min(2.0 ** (attempt + 1), 30.0)


def exceeds_single_request_limit(message: str) -> bool:
    """Waiting cannot fix a request that is larger than the entire token budget."""
    match = re.search(r"Limit\s+([\d,]+),\s*Used\s+[\d,]+,\s*Requested\s+([\d,]+)", message, re.I)
    return bool(match and int(match.group(2).replace(",", "")) > int(match.group(1).replace(",", "")))


def invoke_with_retry(operation: Callable[[], T], on_retry: Callable[[float], None] | None = None) -> T:
    """Retry a provider call without repeating the Jira investigation or its tool calls."""
    waited = 0.0
    for attempt in range(MAX_ATTEMPTS):
        try:
            return operation()
        except Exception as error:
            if not is_rate_limit(error):
                raise
            response = getattr(error, "response", None)
            message = f"{error} {getattr(response, 'text', '')}"
            if exceeds_single_request_limit(message):
                raise RuntimeError("The model request exceeds the provider's per-minute token limit by itself. Use a higher-limit model or reduce the request size.") from error
            headers = getattr(response, "headers", None)
            delay = retry_delay(headers, message, attempt)
            if attempt == MAX_ATTEMPTS - 1 or waited + delay > MAX_TOTAL_WAIT_SECONDS:
                raise RuntimeError("The model provider is still rate-limited after bounded retries. Wait for the quota to reset and run the assessment again.") from error
            logger.warning("Model rate limit reached; retrying the same request in %.1f seconds.", delay)
            if on_retry:
                on_retry(delay)
            time.sleep(delay)
            waited += delay
    raise RuntimeError("Model retry budget exhausted.")
