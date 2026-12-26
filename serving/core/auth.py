"""Optional API key authentication helper (constant-time comparison)."""

from __future__ import annotations

import hmac
from typing import Mapping

from serving.core.config import Settings
from serving.core.errors import ErrorCode, ServingError


def validate_auth_config(settings: Settings) -> None:
    """Fail fast at startup if neither API_KEY nor ALLOW_UNAUTHENTICATED is properly set."""
    has_key = not settings.is_placeholder_secret(settings.api_key)
    if not has_key and not settings.allow_unauthenticated:
        raise ServingError(
            ErrorCode.PREFLIGHT_FAILED,
            "API_KEY is not configured and ALLOW_UNAUTHENTICATED is false. "
            "Inject API_KEY via environment/Secret Manager or explicitly set ALLOW_UNAUTHENTICATED=true for local dev.",
        )


def verify_api_key_headers(headers: Mapping[str, str], settings: Settings) -> None:
    """Verify Authorization Bearer token or X-API-Key header."""
    if settings.allow_unauthenticated and settings.is_placeholder_secret(settings.api_key):
        return

    expected = settings.api_key.strip()
    if settings.is_placeholder_secret(expected):
        raise ServingError(ErrorCode.AUTH_REQUIRED, "Server API key is misconfigured.")

    # Case-insensitive header lookup
    lower_headers = {k.lower(): v for k, v in headers.items()}
    candidate = ""
    auth_header = lower_headers.get("authorization", "")
    if auth_header.lower().startswith("bearer "):
        candidate = auth_header[7:].strip()
    elif "x-api-key" in lower_headers:
        candidate = lower_headers["x-api-key"].strip()

    if not candidate or not hmac.compare_digest(candidate.encode("utf-8"), expected.encode("utf-8")):
        raise ServingError(ErrorCode.AUTH_REQUIRED, "Invalid or missing API key.")
