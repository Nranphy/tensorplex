"""FastAPI HTTP inference server for Tensorplex."""

from __future__ import annotations

import asyncio
import logging
import time
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, AsyncIterator
from uuid import uuid4

from fastapi import Depends, FastAPI, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import ValidationError

from serving.core.artifacts import ArtifactStore
from serving.core.auth import verify_api_key_headers
from serving.core.config import Settings, get_settings
from serving.core.crypto import PayloadCipher
from serving.core.engine_base import EngineRunner, load_engine_runner
from serving.core.errors import ErrorCode, ServingError, classify_engine_error
from serving.core.jobs import JobManager
from serving.core.logging import log_ops
from serving.core.model_loader import ensure_model
from serving.core.preflight import query_gpu_info, run_preflight
from serving.core.schemas import (
    EncryptedEnvelope,
    InferenceRequest,
    InferenceResponse,
    JobCreateRequest,
    JobStatus,
)

logger = logging.getLogger(__name__)


def _error_response(err: ServingError, task_id: str | None = None) -> JSONResponse:
    body: dict[str, Any] = {"error": err.to_dict()}
    if task_id:
        body["task_id"] = task_id
    return JSONResponse(status_code=err.status_code, content=body)


async def _read_json_object(request: Request) -> dict[str, Any]:
    """Parse request body as a JSON object or raise canonical ERR_INVALID_PAYLOAD."""
    try:
        body = await request.json()
    except Exception as exc:
        raise ServingError(ErrorCode.INVALID_PAYLOAD, "Malformed JSON request body.") from exc
    if not isinstance(body, dict):
        raise ServingError(ErrorCode.INVALID_PAYLOAD, "Request body must be a JSON object.")
    return body


def create_app(
    settings: Settings | None = None,
    *,
    runner: EngineRunner | None = None,
) -> FastAPI:
    cfg = settings or get_settings()
    cipher = PayloadCipher.from_settings(cfg)
    artifacts = ArtifactStore(cfg, cipher)
    active_runner: EngineRunner = runner or load_engine_runner(cfg)
    active_runner.attach_artifact_store(artifacts)
    jobs = JobManager(cfg, active_runner)

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        app.state.settings = cfg
        app.state.cipher = cipher
        app.state.artifacts = artifacts
        app.state.runner = active_runner
        app.state.jobs = jobs
        app.state.ready = False
        app.state.startup_error = None

        run_preflight(cfg)
        artifacts.ensure_dir()
        artifacts.cleanup_expired()
        artifacts.start_cleanup_loop()

        async def _bootstrap_engine() -> None:
            try:
                resolved = await asyncio.to_thread(ensure_model, cfg)
                active_runner.set_model_path(resolved)
                await active_runner.start()
                app.state.ready = True
                log_ops(
                    logger,
                    logging.INFO,
                    "Inference engine ready",
                    engine=cfg.engine_type,
                    host=cfg.host,
                    port=cfg.port,
                )
            except asyncio.CancelledError:
                raise
            except BaseException as exc:
                app.state.startup_error = str(exc)
                log_ops(
                    logger,
                    logging.CRITICAL,
                    "Engine bootstrap failed",
                    engine=cfg.engine_type,
                    error=str(exc)[:300],
                )

        bootstrap_task = asyncio.create_task(_bootstrap_engine())
        log_ops(
            logger,
            logging.INFO,
            "HTTP server listening while inference engine initializes",
            engine=cfg.engine_type,
            host=cfg.host,
            port=cfg.port,
        )
        try:
            yield
        finally:
            app.state.ready = False
            log_ops(logger, logging.INFO, "Graceful shutdown initiated", engine=cfg.engine_type)
            if not bootstrap_task.done():
                bootstrap_task.cancel()
                try:
                    await bootstrap_task
                except asyncio.CancelledError:
                    pass
            await artifacts.stop_cleanup_loop()
            await jobs.drain(cfg.shutdown_grace_seconds)
            await active_runner.shutdown(grace_seconds=cfg.shutdown_grace_seconds)
            log_ops(logger, logging.INFO, "Inference server stopped")

    app = FastAPI(
        title="Tensorplex Inference Server",
        version="0.1.0",
        lifespan=lifespan,
        docs_url="/docs",
        redoc_url=None,
    )

    cors_origins = [o.strip() for o in cfg.cors_allow_origins.split(",") if o.strip()]
    if cors_origins:
        app.add_middleware(
            CORSMiddleware,
            allow_origins=cors_origins,
            allow_credentials=False,
            allow_methods=["*"],
            allow_headers=["*"],
            expose_headers=["Content-Disposition", "X-Artifact-Encrypted"],
        )

    web_dir = Path(__file__).resolve().parent.parent / "webui" / "dist"
    if cfg.enable_web_ui and web_dir.is_dir():
        app.mount("/ui", StaticFiles(directory=str(web_dir), html=True), name="web_ui")

        @app.get("/", include_in_schema=False)
        async def root_redirect() -> RedirectResponse:
            return RedirectResponse(url="/ui/")

    @app.exception_handler(ServingError)
    async def _handle_serving_error(_: Request, exc: ServingError) -> JSONResponse:
        return _error_response(exc)

    @app.exception_handler(ValidationError)
    async def _handle_validation_error(_: Request, exc: ValidationError) -> JSONResponse:
        return _error_response(
            ServingError(
                ErrorCode.INVALID_PAYLOAD,
                "Invalid request payload.",
                details={"errors": exc.errors()},
            )
        )

    def require_auth(request: Request) -> None:
        verify_api_key_headers(request.headers, cfg)

    @app.get("/health")
    async def health() -> dict[str, Any]:
        gpu_count, _, total_vram_gb, free_vram_gb = query_gpu_info()
        engine_health = await active_runner.health()
        startup_error = getattr(app.state, "startup_error", None)
        status = (
            "error"
            if startup_error
            else ("ok" if engine_health.get("ready") else "starting")
        )
        return {
            "status": status,
            "startup_error": startup_error,
            "engine": cfg.engine_type,
            "model_id": cfg.model_id,
            "payload_encryption_enabled": cfg.payload_encryption_enabled,
            "output_encryption_enabled": cfg.output_encryption_enabled,
            "payload_encryption_kid": cfg.payload_encryption_kid if cipher.enabled else "",
            "request_timeout_seconds": cfg.request_timeout_seconds,
            "output_retention_seconds": cfg.output_retention_seconds,
            "engine_ready": bool(engine_health.get("ready")),
            "gpu_count": gpu_count,
            "vram_total_gb": round(total_vram_gb, 2),
            "vram_free_gb": round(free_vram_gb, 2),
        }

    @app.get("/ready")
    async def ready() -> JSONResponse:
        engine_health = await active_runner.health()
        is_ready = bool(getattr(app.state, "ready", False) and engine_health.get("ready"))
        status_code = 200 if is_ready else 503
        return JSONResponse(status_code=status_code, content={"ready": is_ready, "engine": cfg.engine_type})

    @app.get("/v1/models", dependencies=[Depends(require_auth)])
    async def list_models() -> dict[str, Any]:
        return {
            "object": "list",
            "data": [
                {
                    "id": cfg.model_id,
                    "object": "model",
                    "owned_by": "tensorplex",
                }
            ],
        }

    @app.post("/v1/infer", dependencies=[Depends(require_auth)])
    async def infer(request: Request) -> JSONResponse:
        body = await _read_json_object(request)
        encrypted_mode = False
        if "ciphertext" in body and "nonce" in body and "kid" in body:
            envelope = EncryptedEnvelope(**body)
            decrypted = cipher.decrypt_dict(envelope)
            req = InferenceRequest(**decrypted)
            encrypted_mode = True
        else:
            if cfg.payload_encryption_enabled:
                raise ServingError(
                    ErrorCode.INVALID_PAYLOAD,
                    "PAYLOAD_ENCRYPTION_ENABLED=true requires an AES-256-GCM encrypted envelope.",
                )
            req = InferenceRequest(**body)

        output, latency_ms = await jobs.run_sync(
            task_id=req.task_id,
            task_type=req.task_type,
            payload=req.payload,
            timeout_seconds=req.timeout_seconds,
        )
        resp = InferenceResponse(
            task_id=req.task_id,
            status=JobStatus.SUCCEEDED,
            engine=cfg.engine_type,
            latency_ms=latency_ms,
            output=output,
        )
        resp_dict = resp.model_dump()
        if (encrypted_mode or cfg.payload_encryption_enabled) and cipher.enabled:
            return JSONResponse(status_code=200, content=cipher.encrypt_dict(resp_dict).model_dump())
        return JSONResponse(status_code=200, content=resp_dict)

    @app.post("/v1/chat/completions", dependencies=[Depends(require_auth)])
    async def chat_completions(request: Request) -> JSONResponse:
        if cfg.payload_encryption_enabled:
            raise ServingError(
                ErrorCode.INVALID_PAYLOAD,
                "Plaintext /v1/chat/completions is disabled when PAYLOAD_ENCRYPTION_ENABLED=true. "
                "Send an AES-256-GCM envelope to POST /v1/infer with task_type='chat'.",
            )
        task_id = uuid4().hex
        start = time.monotonic()
        payload = await _read_json_object(request)
        payload.setdefault("model", cfg.model_id)
        try:
            output, _ = await jobs.run_sync(
                task_id=task_id,
                task_type="chat",
                payload=payload,
            )
            return JSONResponse(status_code=200, content=output)
        except ServingError:
            raise
        except Exception as exc:
            err = classify_engine_error(exc)
            log_ops(
                logger,
                logging.ERROR,
                "Chat completion failed",
                task_id=task_id,
                error_code=err.code.value,
                latency_ms=round((time.monotonic() - start) * 1000.0, 2),
            )
            return _error_response(err, task_id=task_id)

    @app.post("/v1/completions", dependencies=[Depends(require_auth)])
    async def completions(request: Request) -> JSONResponse:
        if cfg.payload_encryption_enabled:
            raise ServingError(
                ErrorCode.INVALID_PAYLOAD,
                "Plaintext /v1/completions is disabled when PAYLOAD_ENCRYPTION_ENABLED=true. "
                "Send an AES-256-GCM envelope to POST /v1/infer with task_type='completion'.",
            )
        task_id = uuid4().hex
        payload = await _read_json_object(request)
        payload.setdefault("model", cfg.model_id)
        output, _ = await jobs.run_sync(
            task_id=task_id,
            task_type="completion",
            payload=payload,
        )
        return JSONResponse(status_code=200, content=output)

    @app.post("/v1/jobs", status_code=202, dependencies=[Depends(require_auth)])
    async def create_job(request: Request) -> JSONResponse:
        body = await _read_json_object(request)
        encrypted_mode = False
        if "ciphertext" in body and "nonce" in body and "kid" in body:
            envelope = EncryptedEnvelope(**body)
            decrypted = cipher.decrypt_dict(envelope)
            req = JobCreateRequest(**decrypted)
            encrypted_mode = True
        else:
            if cfg.payload_encryption_enabled:
                raise ServingError(
                    ErrorCode.INVALID_PAYLOAD,
                    "PAYLOAD_ENCRYPTION_ENABLED=true requires an AES-256-GCM encrypted envelope.",
                )
            req = JobCreateRequest(**body)

        record = jobs.submit(
            task_type=req.task_type,
            payload=req.payload,
            timeout_seconds=req.timeout_seconds,
            encrypted_response=encrypted_mode or cfg.payload_encryption_enabled,
        )
        data = record.model_dump()
        if (encrypted_mode or cfg.payload_encryption_enabled) and cipher.enabled:
            return JSONResponse(status_code=202, content=cipher.encrypt_dict(data).model_dump())
        return JSONResponse(status_code=202, content=data)

    @app.get("/v1/jobs/{job_id}", dependencies=[Depends(require_auth)])
    async def get_job(job_id: str, request: Request) -> JSONResponse:
        record = jobs.get(job_id)
        data = record.model_dump()
        want_encrypted = (
            cfg.payload_encryption_enabled
            or jobs.is_encrypted_job(job_id)
            or request.headers.get("x-encrypt-response", "").lower() == "true"
        )
        if want_encrypted and cipher.enabled:
            return JSONResponse(status_code=200, content=cipher.encrypt_dict(data).model_dump())
        return JSONResponse(status_code=200, content=data)

    @app.delete("/v1/jobs/{job_id}", dependencies=[Depends(require_auth)])
    async def cancel_job(job_id: str) -> JSONResponse:
        record = jobs.cancel(job_id)
        return JSONResponse(status_code=200, content=record.model_dump())

    @app.get("/v1/files", dependencies=[Depends(require_auth)])
    async def list_files() -> dict[str, Any]:
        return {"data": await artifacts.list_artifacts_async()}

    @app.get("/v1/files/{artifact_id}", dependencies=[Depends(require_auth)])
    async def download_file(
        artifact_id: str,
        decrypt: bool | None = Query(
            default=None,
            description="Decrypt TPX1 encrypted artifact on the fly (disabled when OUTPUT_ENCRYPTION_ENABLED=true)",
        ),
    ) -> Response:
        file_path, meta = artifacts.get_file_path(artifact_id)
        is_encrypted = bool(meta.get("encrypted"))

        # Strict mode: when OUTPUT_ENCRYPTION_ENABLED=true, never transmit plaintext through gateways.
        if cfg.output_encryption_enabled and is_encrypted:
            if decrypt is True:
                raise ServingError(
                    ErrorCode.INVALID_PAYLOAD,
                    "Server-side decryption is disabled when OUTPUT_ENCRYPTION_ENABLED=true. "
                    "Fetch the TPX1 ciphertext (decrypt=false) and decrypt on the client.",
                )
            effective_decrypt = False
        else:
            effective_decrypt = True if decrypt is None else decrypt

        # Stream directly from disk when plaintext or when returning raw encrypted TPX1 blob
        if not is_encrypted or not effective_decrypt:
            media_type = (
                "application/octet-stream"
                if (is_encrypted and not effective_decrypt)
                else str(meta.get("content_type") or "application/octet-stream")
            )
            download_name = (
                str(meta["stored_name"])
                if (is_encrypted and not effective_decrypt)
                else str(meta.get("filename") or f"{artifact_id}.bin")
            )
            return FileResponse(
                path=file_path,
                media_type=media_type,
                headers={
                    "Content-Disposition": f'inline; filename="{download_name}"',
                    "X-Artifact-Encrypted": "true" if (is_encrypted and not effective_decrypt) else "false",
                },
            )

        # Historical encrypted artifact with on-the-fly decryption (only when OUTPUT_ENCRYPTION_ENABLED=false)
        blob, meta = await artifacts.load_artifact_async(artifact_id, decrypt=True)
        media_type = str(meta.get("content_type") or "application/octet-stream")
        download_name = str(meta.get("filename") or f"{artifact_id}.bin")
        return Response(
            content=blob,
            media_type=media_type,
            headers={
                "Content-Disposition": f'inline; filename="{download_name}"',
                "X-Artifact-Encrypted": "false",
            },
        )

    @app.delete("/v1/files/{artifact_id}", dependencies=[Depends(require_auth)])
    async def delete_file(artifact_id: str) -> dict[str, Any]:
        return await artifacts.delete_artifact_async(artifact_id)

    return app
