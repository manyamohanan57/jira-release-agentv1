from types import SimpleNamespace

import pytest

from app import model_retry


class RateLimitError(RuntimeError):
    status_code = 429

    def __init__(self, message, headers=None):
        super().__init__(message)
        self.response = SimpleNamespace(headers=headers or {}, text=message)


def test_retries_groq_tpm_limit_using_provider_hint(monkeypatch):
    delays = []
    attempts = []
    monkeypatch.setattr(model_retry.time, "sleep", delays.append)

    def call():
        attempts.append(1)
        if len(attempts) == 1:
            raise RateLimitError("Limit 8000, Used 4024, Requested 4225. Please try again in 1.8675s.")
        return "success"

    assert model_retry.invoke_with_retry(call) == "success"
    assert len(attempts) == 2
    assert delays == pytest.approx([2.3675])


def test_retry_after_header_takes_precedence(monkeypatch):
    delays = []
    attempts = []
    monkeypatch.setattr(model_retry.time, "sleep", delays.append)

    def call():
        attempts.append(1)
        if len(attempts) == 1:
            raise RateLimitError("Please try again in 10s.", {"retry-after": "3"})
        return True

    assert model_retry.invoke_with_retry(call)
    assert delays == [3.5]


def test_no_retry_when_request_exceeds_total_token_budget(monkeypatch):
    monkeypatch.setattr(model_retry.time, "sleep", lambda seconds: pytest.fail("Unexpected sleep"))

    def call():
        raise RateLimitError("Limit 8000, Used 0, Requested 9000.")

    with pytest.raises(RuntimeError, match="per-minute token limit by itself"):
        model_retry.invoke_with_retry(call)


def test_no_retry_for_non_rate_limit_error(monkeypatch):
    monkeypatch.setattr(model_retry.time, "sleep", lambda seconds: pytest.fail("Unexpected sleep"))

    def call():
        raise ValueError("invalid API key")

    with pytest.raises(ValueError, match="invalid API key"):
        model_retry.invoke_with_retry(call)
