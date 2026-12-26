"""Standardized error codes and exception classes for Tensorplex."""

from __future__ import annotations

from enum import Enum
from typing import Any


class ErrorCode(str, Enum):
    """Canonical error codes returned to clients and logged for ops."""

    AUTH_REQUIRED = "ERR_AUTH"
    INVALID_PAYLOAD = "ERR_INVALID_PAYLOAD"
    DECRYPT_FAILED = "ERR_DECRYPT_FAILED"
    ENCRYPT_FAILED = "ERR_ENCRYPT_FAILED"
    MODEL_NOT_READY = "ERR_MODEL_NOT_READY"
    JOB_NOT_FOUND = "ERR_JOB_NOT_FOUND"
    JOB_CANCELLED = "ERR_JOB_CANCELLED"
    CONCURRENCY_LIMIT = "ERR_CONCURRENCY_LIMIT"
    OOM = "ERR_OOM"
    TIMEOUT = "ERR_TIMEOUT"
    ENGINE_CRASH = "ERR_ENGINE_CRASH"
    STORAGE_FULL = "ERR_STORAGE_FULL"
    PREFLIGHT_FAILED = "ERR_PREFLIGHT_FAILED"
    INTERNAL = "ERR_INTERNAL"


_HTTP_STATUS_MAP: dict[ErrorCode, int] = {
    ErrorCode.AUTH_REQUIRED: 401,
    ErrorCode.INVALID_PAYLOAD: 400,
    ErrorCode.DECRYPT_FAILED: 400,
    ErrorCode.ENCRYPT_FAILED: 500,
    ErrorCode.MODEL_NOT_READY: 503,
    ErrorCode.JOB_NOT_FOUND: 404,
    ErrorCode.JOB_CANCELLED: 409,
    ErrorCode.CONCURRENCY_LIMIT: 429,
    ErrorCode.OOM: 507,
    ErrorCode.TIMEOUT: 504,
    ErrorCode.ENGINE_CRASH: 502,
    ErrorCode.STORAGE_FULL: 507,
    ErrorCode.PREFLIGHT_FAILED: 500,
    ErrorCode.INTERNAL: 500,
}


class ServingError(Exception):
    """Structured serving exception convertible to HTTP JSON error envelope."""

    def __init__(
        self,
        code: ErrorCode,
        message: str,
        *,
        status_code: int | None = None,
        retryable: bool = False,
        details: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status_code = status_code or _HTTP_STATUS_MAP.get(code, 500)
        self.retryable = retryable
        self.details = details or {}

    def to_dict(self) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "code": self.code.value,
            "message": self.message,
            "retryable": self.retryable,
        }
        if self.details:
            payload["details"] = self.details
        return payload


def classify_engine_error(exc: BaseException) -> ServingError:
    """Classify low-level engine / runtime exceptions into canonical ServingError."""
    if isinstance(exc, ServingError):
        return exc

    msg = str(exc)
    lowered = msg.lower()
    if any(tok in lowered for tok in ("out of memory", "cuda oom", "oom", "allocation failed")):
        return ServingError(
            ErrorCode.OOM,
            "Inference engine ran out of memory (GPU VRAM or host RAM).",
            retryable=False,
        )
    if isinstance(exc, TimeoutError) or "timeout" in lowered or "timed out" in lowered:
        return ServingError(
            ErrorCode.TIMEOUT,
            "Inference request timed out.",
            retryable=True,
        )
    if "no space left on device" in lowered:
        return ServingError(
            ErrorCode.STORAGE_FULL,
            "Insufficient disk space for model cache or outputs.",
            retryable=False,
        )
    return ServingError(
        ErrorCode.INTERNAL,
        "Internal inference error.",
        retryable=False,
    )
