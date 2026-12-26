"""vLLM-Omni subprocess runner for multimodal / multi-stage models."""

from __future__ import annotations

import logging
import shlex
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

import httpx

from serving.core.config import Settings
from serving.core.engine_base import EngineRunner
from serving.core.errors import ErrorCode, ServingError
from serving.core.logging import log_ops

logger = logging.getLogger(__name__)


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
        try:
            async with httpx.AsyncClient(timeout=float(timeout_seconds)) as client:
                resp = await client.post(url, json=body)
        except httpx.TimeoutException as exc:
            raise ServingError(ErrorCode.TIMEOUT, "vLLM-Omni request timed out.", retryable=True) from exc
        except httpx.HTTPError as exc:
            raise ServingError(ErrorCode.ENGINE_CRASH, "Failed to reach local vLLM-Omni server.", retryable=True) from exc

        self.raise_for_engine_http_error(resp)

        content_type = resp.headers.get("content-type", "application/octet-stream")
        if "application/json" in content_type:
            return resp.json()

        if self.artifact_store is not None:
            artifact = await self.artifact_store.save_bytes_async(
                resp.content,
                content_type=content_type,
                return_base64=return_base64,
            )
            return {
                "type": "artifact",
                "artifact": artifact,
                "artifacts": [artifact],
            }

        return {"content_type": content_type, "size_bytes": len(resp.content)}

    async def shutdown(self, grace_seconds: int = 30) -> None:
        self.terminate_subprocess(grace_seconds=grace_seconds)


def create_runner(settings: Settings) -> EngineRunner:
    return VLLMOmniRunner(settings)
