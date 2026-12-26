"""Container entrypoint for the Tensorplex HTTP inference server."""

from __future__ import annotations

import logging
import sys

import uvicorn

from serving.core.auth import validate_auth_config
from serving.core.config import get_settings
from serving.core.crypto import PayloadCipher
from serving.core.errors import ServingError
from serving.core.logging import configure_logging, log_ops

logger = logging.getLogger(__name__)


def main() -> int:
    settings = get_settings()
    configure_logging(
        level=settings.log_level,
        redact_content=settings.log_redact_content,
        instance_id=settings.instance_id,
    )

    try:
        validate_auth_config(settings)
        PayloadCipher.from_settings(settings)
    except ServingError as exc:
        log_ops(
            logger,
            logging.CRITICAL,
            "Startup validation failed",
            error_code=exc.code.value,
            reason=exc.message,
        )
        return 1

    log_ops(
        logger,
        logging.INFO,
        "Starting Tensorplex inference server",
        engine=settings.engine_type,
        model_id=settings.model_id,
        host=settings.host,
        port=settings.port,
        payload_encryption_enabled=settings.payload_encryption_enabled,
        output_encryption_enabled=settings.output_encryption_enabled,
        log_redact_content=settings.log_redact_content,
    )

    uvicorn.run(
        "serving.app:create_app",
        factory=True,
        host=settings.host,
        port=settings.port,
        log_config=None,
        access_log=False,
        timeout_graceful_shutdown=settings.shutdown_grace_seconds,
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
