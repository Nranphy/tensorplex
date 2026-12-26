"""Engine-agnostic model download and path resolution.

Keeps model fetching decoupled from individual inference engine runners so every
engine (vLLM, vLLM-Omni, future backends) can share one configurable
strategy for persistent volumes vs. ephemeral container disks.
"""

from __future__ import annotations

import logging
from pathlib import Path

from serving.core.config import Settings
from serving.core.errors import ErrorCode, ServingError
from serving.core.logging import log_ops

logger = logging.getLogger(__name__)


def parse_patterns(raw: str) -> list[str] | None:
    """Parse a comma-separated list of glob patterns."""
    items = [part.strip() for part in (raw or "").split(",") if part.strip()]
    return items or None


def ensure_model(settings: Settings) -> str:
    """Optionally download the configured Hugging Face repo before engine startup.

    Returns the effective model reference/path that engines should load:
    - If AUTO_DOWNLOAD_MODEL is false, returns settings.model_id unchanged.
    - If settings.model_id already exists locally, skips download and returns it.
    - If MODEL_DOWNLOAD_DIR is set, downloads directly into that directory (local_dir)
      and returns it.
    - Otherwise downloads into the HF_HOME cache and returns settings.model_id.
    """
    if not settings.auto_download_model:
        return settings.model_id

    model_id = (settings.model_id or "").strip()
    if not model_id:
        raise ServingError(
            ErrorCode.PREFLIGHT_FAILED,
            "AUTO_DOWNLOAD_MODEL=true requires MODEL_ID to be set.",
        )

    # Skip download when MODEL_ID already points to an existing local file or directory.
    if Path(model_id).exists():
        log_ops(
            logger,
            logging.INFO,
            "Skipping model download; local path already exists",
            model_id=model_id,
            engine=settings.engine_type,
        )
        return model_id

    from scripts.download_model import download_hf_repo

    token = None if settings.is_placeholder_secret(settings.hf_token) else settings.hf_token.strip()
    local_dir = settings.model_download_dir.strip() or None
    allow_patterns = parse_patterns(settings.model_allow_patterns)
    ignore_patterns = parse_patterns(settings.model_ignore_patterns)

    if local_dir:
        Path(local_dir).mkdir(parents=True, exist_ok=True)
    Path(settings.hf_home).mkdir(parents=True, exist_ok=True)

    log_ops(
        logger,
        logging.INFO,
        "Downloading model before engine startup",
        model_id=model_id,
        revision=settings.model_revision,
        target_mode="local_dir" if local_dir else "hf_cache",
        download_dir=local_dir or settings.hf_home,
        has_hf_token=bool(token),
        allow_patterns=allow_patterns,
        ignore_patterns=ignore_patterns,
        engine=settings.engine_type,
    )

    try:
        resolved_path = download_hf_repo(
            repo_id=model_id,
            revision=settings.model_revision,
            cache_dir=settings.hf_home,
            local_dir=local_dir,
            allow_patterns=allow_patterns,
            ignore_patterns=ignore_patterns,
            token=token,
        )
    except Exception as exc:
        msg = str(exc)
        lowered = msg.lower()
        if "no space left on device" in lowered:
            raise ServingError(
                ErrorCode.STORAGE_FULL,
                "Insufficient disk space while downloading model weights.",
            ) from exc
        if "401" in lowered or "403" in lowered or "gated" in lowered:
            raise ServingError(
                ErrorCode.AUTH_REQUIRED,
                "Model download denied by Hugging Face. Check HF_TOKEN and repo access.",
            ) from exc
        raise ServingError(
            ErrorCode.PREFLIGHT_FAILED,
            f"Failed to download model '{model_id}': {msg[:300]}",
        ) from exc

    log_ops(
        logger,
        logging.INFO,
        "Model download ready",
        model_id=model_id,
        resolved_path=resolved_path if local_dir else settings.hf_home,
        engine=settings.engine_type,
    )
    return local_dir or model_id
