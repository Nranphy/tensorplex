"""vLLM-Omni subprocess runner for multimodal / multi-stage models."""

from __future__ import annotations

import asyncio
import base64
import json
import logging
import shlex
import shutil
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

import httpx

from serving.core.config import Settings
from serving.core.engine_base import EngineRunner
from serving.core.errors import ErrorCode, ServingError
from serving.core.logging import log_ops

logger = logging.getLogger(__name__)

_VIDEO_ENDPOINTS = frozenset({"/v1/videos", "/v1/videos/sync"})
_IMAGE_FIELD_EXT = {
    "image/png": "png",
    "image/jpeg": "jpg",
    "image/webp": "webp",
    "image/gif": "gif",
}


def decode_image_field(value: str, default_name: str) -> tuple[str, bytes, str]:
    """Decode a data URL (`data:image/png;base64,...`) or raw Base64 image into an upload tuple."""
    raw_str = value.strip()
    mime = "image/png"
    b64_part = raw_str
    if raw_str.startswith("data:") and "," in raw_str:
        header, b64_part = raw_str.split(",", 1)
        mime_part = header[5:].split(";", 1)[0].strip().lower()
        if mime_part:
            mime = mime_part
    try:
        data = base64.b64decode(b64_part, validate=False)
    except Exception as exc:
        raise ServingError(ErrorCode.INVALID_PAYLOAD, f"Invalid Base64 image data in '{default_name}'.") from exc
    ext = _IMAGE_FIELD_EXT.get(mime, "png")
    return f"{default_name}.{ext}", data, mime


def build_video_multipart(body: dict[str, Any]) -> tuple[dict[str, str], list[tuple[str, tuple[str, bytes, str]]]]:
    """Convert a JSON video payload into `multipart/form-data` fields & files for vLLM-Omni."""
    data: dict[str, str] = {}
    files: list[tuple[str, tuple[str, bytes, str]]] = []

    working = dict(body)
    # Map WebUI's `image` alias to vLLM-Omni's `input_reference` if caller did not set it directly
    if "image" in working and "input_reference" not in working:
        working["input_reference"] = working.pop("image")

    for key, val in working.items():
        if val is None:
            continue
        if key in ("input_reference", "last_image", "image") and isinstance(val, str) and val.strip():
            # Pass HTTP(S) URLs as plain form fields; decode data URLs / Base64 as binary uploads
            if val.strip().startswith(("http://", "https://")):
                data[key] = val.strip()
            else:
                files.append((key, decode_image_field(val, key)))
        elif isinstance(val, bool):
            data[key] = "true" if val else "false"
        elif isinstance(val, (dict, list)):
            data[key] = json.dumps(val, ensure_ascii=False)
        else:
            data[key] = str(val)

    return data, files


class VLLMOmniRunner(EngineRunner):
    """Manages a local `vllm serve ... --omni` subprocess bound to 127.0.0.1."""

    name = "vllm-omni"

    def _resolve_vllm_bin(self) -> str:
        venv_bin = Path(sys.executable).with_name("vllm")
        if venv_bin.is_file():
            return str(venv_bin)
        return shutil.which("vllm") or "vllm"

    def _build_command(self) -> list[str]:
        s = self.settings
        cmd = [
            self._resolve_vllm_bin(),
            "serve",
            self.model_path,
            "--omni",
            "--host",
            s.engine_host,
            "--port",
            str(s.engine_port),
        ]
        if self.model_path != s.model_id:
            cmd.extend(["--served-model-name", s.model_id])
        if s.model_revision and s.model_revision != "main" and not Path(self.model_path).exists():
            cmd.extend(["--revision", s.model_revision])
        if s.omni_stage_config_path.strip():
            cmd.extend(["--stage-configs-path", s.omni_stage_config_path.strip()])
        if s.quantization.strip():
            cmd.extend(["--quantization", s.quantization.strip()])
        if s.trust_remote_code:
            cmd.append("--trust-remote-code")
        if s.extra_engine_args.strip():
            cmd.extend(shlex.split(s.extra_engine_args))
        return cmd

    async def start(self) -> None:
        cmd = self._build_command()
        log_ops(
            logger,
            logging.INFO,
            "Launching local vLLM-Omni subprocess",
            engine=self.name,
            model_id=self.settings.model_id,
            stage_config=bool(self.settings.omni_stage_config_path.strip()),
        )
        self.process = subprocess.Popen(cmd, env=self.build_subprocess_env(), text=True)
        await self.wait_until_http_ready("/health")

    async def health(self) -> dict[str, Any]:
        return await self.probe_http_health("/health")

    async def _save_binary_output(
        self,
        content: bytes,
        content_type: str,
        *,
        return_base64: bool,
        extra: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        if self.artifact_store is not None:
            artifact = await self.artifact_store.save_bytes_async(
                content,
                content_type=content_type,
                return_base64=return_base64,
            )
            result: dict[str, Any] = {
                "type": "artifact",
                "artifact": artifact,
                "artifacts": [artifact],
            }
            if extra:
                result.update(extra)
            return result
        return {"content_type": content_type, "size_bytes": len(content)}

    async def _poll_and_fetch_video(
        self,
        client: httpx.AsyncClient,
        video_id: str,
        timeout_seconds: int,
        *,
        return_base64: bool,
    ) -> dict[str, Any]:
        """Poll vLLM-Omni GET /v1/videos/{id} until completed, then download /content."""
        deadline = time.monotonic() + timeout_seconds
        status_url = f"{self.settings.engine_base_url}/v1/videos/{video_id}"
        content_url = f"{status_url}/content"

        while time.monotonic() < deadline:
            poll_resp = await client.get(status_url, timeout=30.0)
            self.raise_for_engine_http_error(poll_resp)
            info = poll_resp.json()
            status = str(info.get("status", "")).lower()

            if status in ("completed", "succeeded"):
                content_resp = await client.get(content_url, timeout=float(timeout_seconds))
                self.raise_for_engine_http_error(content_resp)
                ctype = content_resp.headers.get("content-type", "video/mp4")
                return await self._save_binary_output(
                    content_resp.content,
                    ctype,
                    return_base64=return_base64,
                    extra={"video_id": video_id},
                )

            if status in ("failed", "cancelled", "error"):
                err_detail = str(info.get("error") or f"vLLM-Omni video job {status}")
                if "out of memory" in err_detail.lower() or "oom" in err_detail.lower():
                    raise ServingError(ErrorCode.OOM, "vLLM-Omni reported out-of-memory error.")
                raise ServingError(ErrorCode.ENGINE_CRASH, f"vLLM-Omni video generation {status}.")

            await asyncio.sleep(2.0)

        raise ServingError(
            ErrorCode.TIMEOUT,
            f"vLLM-Omni video generation timed out after {timeout_seconds}s.",
            retryable=True,
        )

    async def infer(
        self,
        *,
        task_type: str,
        payload: dict[str, Any],
        timeout_seconds: int,
    ) -> dict[str, Any]:
        self.assert_running()

        body = dict(payload)
        endpoint = str(body.pop("_endpoint", "/v1/chat/completions"))
        return_base64 = bool(body.pop("_return_base64", False))
        if not endpoint.startswith("/"):
            endpoint = "/" + endpoint
        body.setdefault("model", self.settings.model_id)

        url = f"{self.settings.engine_base_url}{endpoint}"
        is_video_multipart = endpoint in _VIDEO_ENDPOINTS

        try:
            async with httpx.AsyncClient(timeout=float(timeout_seconds)) as client:
                if is_video_multipart:
                    form_data, form_files = build_video_multipart(body)
                    resp = await client.post(url, data=form_data, files=form_files or None)
                else:
                    resp = await client.post(url, json=body)

                self.raise_for_engine_http_error(resp)
                content_type = resp.headers.get("content-type", "application/octet-stream")

                if "application/json" in content_type:
                    parsed = resp.json()
                    # Async POST /v1/videos returns {"id": "...", "status": "queued"|"in_progress"}
                    if (
                        is_video_multipart
                        and isinstance(parsed, dict)
                        and parsed.get("id")
                        and str(parsed.get("status", "")).lower()
                        in ("queued", "in_progress", "pending", "processing", "running", "completed", "succeeded")
                    ):
                        return await self._poll_and_fetch_video(
                            client,
                            str(parsed["id"]),
                            timeout_seconds,
                            return_base64=return_base64,
                        )
                    return parsed

                return await self._save_binary_output(
                    resp.content,
                    content_type,
                    return_base64=return_base64,
                )
        except ServingError:
            raise
        except httpx.TimeoutException as exc:
            raise ServingError(ErrorCode.TIMEOUT, "vLLM-Omni request timed out.", retryable=True) from exc
        except httpx.HTTPError as exc:
            raise ServingError(ErrorCode.ENGINE_CRASH, "Failed to reach local vLLM-Omni server.", retryable=True) from exc

    async def shutdown(self, grace_seconds: int = 30) -> None:
        self.terminate_subprocess(grace_seconds=grace_seconds)


def create_runner(settings: Settings) -> EngineRunner:
    return VLLMOmniRunner(settings)
