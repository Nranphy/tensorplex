"""Unit tests for API key authentication and structured log content redaction."""

from __future__ import annotations

import json
import logging

import pytest

from serving.core.auth import validate_auth_config, verify_api_key_headers
from serving.core.config import Settings
from serving.core.errors import ErrorCode, ServingError
from serving.core.logging import JsonRedactingFormatter


def test_auth_requires_key_unless_unauthenticated_allowed() -> None:
    with pytest.raises(ServingError) as exc:
        validate_auth_config(Settings(api_key="", allow_unauthenticated=False))
    assert exc.value.code == ErrorCode.PREFLIGHT_FAILED

    validate_auth_config(Settings(api_key="", allow_unauthenticated=True))


def test_verify_api_key_headers_bearer_and_x_api_key() -> None:
    cfg = Settings(api_key="super-secret-token", allow_unauthenticated=False)
    verify_api_key_headers({"Authorization": "Bearer super-secret-token"}, cfg)
    verify_api_key_headers({"X-API-Key": "super-secret-token"}, cfg)

    with pytest.raises(ServingError) as exc:
        verify_api_key_headers({"Authorization": "Bearer wrong"}, cfg)
    assert exc.value.code == ErrorCode.AUTH_REQUIRED


def test_json_formatter_redacts_sensitive_fields() -> None:
    formatter = JsonRedactingFormatter(redact_content=True, instance_id="node-1")
    record = logging.LogRecord(
        name="tensorplex.test",
        level=logging.INFO,
        pathname=__file__,
        lineno=1,
        msg="request processed",
        args=(),
        exc_info=None,
    )
    record.ops = {
        "task_id": "abc123",
        "latency_ms": 42.5,
        "prompt": "top secret prompt",
        "hf_token": "hf_secret_123",
        "nested": {"messages": [{"role": "user", "content": "private"}]},
    }
    parsed = json.loads(formatter.format(record))
    assert parsed["task_id"] == "abc123"
    assert parsed["latency_ms"] == 42.5
    assert parsed["prompt"] == "[REDACTED]"
    assert parsed["hf_token"] == "[REDACTED]"
    assert parsed["nested"]["messages"] == "[REDACTED]"
    assert "top secret prompt" not in json.dumps(parsed)
    assert "hf_secret_123" not in json.dumps(parsed)
