"""Structured JSON logging with strict content redaction by default."""

from __future__ import annotations

import json
import logging
import sys
from datetime import datetime, timezone
from typing import Any

# Sensitive keys that are NEVER emitted verbatim when LOG_REDACT_CONTENT=true.
SENSITIVE_KEYS = frozenset(
    {
        "prompt",
        "prompts",
        "negative_prompt",
        "messages",
        "input",
        "inputs",
        "content",
        "text",
        "audio",
        "image",
        "images",
        "video",
        "media",
        "output",
        "outputs",
        "workflow",
        "payload",
        "ciphertext",
        "nonce",
        "api_key",
        "authorization",
        "hf_token",
        "token",
        "secret",
        "password",
        "payload_encryption_key_b64",
    }
)


def _redact_value(key: str, value: Any, redact: bool) -> Any:
    if not redact:
        return value
    if key.lower() in SENSITIVE_KEYS:
        return "[REDACTED]"
    if isinstance(value, dict):
        return {k: _redact_value(str(k), v, redact) for k, v in value.items()}
    if isinstance(value, list):
        return [
            _redact_value(key, item, redact) if isinstance(item, dict) else item
            for item in value[:10]
        ]
    return value


class JsonRedactingFormatter(logging.Formatter):
    """Formats logs as single-line JSON and strips sensitive fields."""

    def __init__(self, *, redact_content: bool = True, instance_id: str = "") -> None:
        super().__init__()
        self.redact_content = redact_content
        self.instance_id = instance_id

    def format(self, record: logging.LogRecord) -> str:
        entry: dict[str, Any] = {
            "ts": datetime.now(timezone.utc).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "msg": record.getMessage(),
        }
        if self.instance_id:
            entry["instance_id"] = self.instance_id

        extra = getattr(record, "ops", None)
        if isinstance(extra, dict):
            for key, value in extra.items():
                entry[key] = _redact_value(str(key), value, self.redact_content)

        if record.exc_info:
            entry["exc_type"] = record.exc_info[0].__name__ if record.exc_info[0] else "Exception"
            entry["exc_msg"] = str(record.exc_info[1])[:300]

        return json.dumps(entry, ensure_ascii=False, default=str)


def configure_logging(*, level: str = "INFO", redact_content: bool = True, instance_id: str = "") -> None:
    """Configure root logger for stdout JSON structured logging."""
    root = logging.getLogger()
    root.setLevel(getattr(logging, level.upper(), logging.INFO))
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(
        JsonRedactingFormatter(redact_content=redact_content, instance_id=instance_id)
    )
    root.handlers.clear()
    root.addHandler(handler)

    # Silence noisy third-party loggers that might dump request details.
    for noisy in ("uvicorn.access", "httpx", "httpcore"):
        logging.getLogger(noisy).setLevel(logging.WARNING)


def log_ops(logger: logging.Logger, level: int, message: str, **fields: Any) -> None:
    """Emit a structured operational log entry."""
    logger.log(level, message, extra={"ops": fields})
