"""vLLM-Omni subprocess runner for multimodal / multi-stage models."""

from __future__ import annotations

import asyncio
import logging
import os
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
        env = os.environ.copy()
        env["HF_HOME"] = self.settings.hf_home
        if not self.settings.is_placeholder_secret(self.settings.hf_token):
            env["HF_TOKEN"] = self.settings.hf_token

        log_ops(
            logger,
            logging.INFO,
            "Launching local vLLM-Omni subprocess",
            engine=self.name,
            model_id=self.settings.model_id,
            stage_config=bool(self.settings.omni_stage_config_path.strip()),
        )
        self.process = subprocess.Popen(cmd, env=env, text=True)
        await self._wait_until_ready()

    async def _wait_until_ready(self) -> None:
        deadline = time.monotonic() + self.settings.engine_startup_timeout_seconds
        url = f"{self.settings.engine_base_url}/health"
        async with httpx.AsyncClient(timeout=5.0) as client:
            while time.monotonic() < deadline:
                if self.process is not None and self.process.poll() is not None:
                    raise ServingError(
                        ErrorCode.ENGINE_CRASH,
                        f"vLLM-Omni subprocess exited prematurely with code {self.process.returncode}.",
                    )
                try:
                    resp = await client.get(url)
                    if resp.status_code == 200:
                        log_ops(logger, logging.INFO, "vLLM-Omni engine ready", engine=self.name)
                        return
                except httpx.HTTPError:
                    pass
                await asyncio.sleep(self.settings.engine_health_interval_seconds)

        self.terminate_subprocess(grace_seconds=10)
        raise ServingError(
            ErrorCode.TIMEOUT,
            f"vLLM-Omni failed to become ready within {self.settings.engine_startup_timeout_seconds}s.",
        )

    async def health(self) -> dict[str, Any]:
        if self.process is None or self.process.poll() is not None:
            return {"ready": False, "engine": self.name, "reason": "process_not_running"}
        try:
            async with httpx.AsyncClient(timeout=3.0) as client:
                resp = await client.get(f"{self.settings.engine_base_url}/health")
                return {"ready": resp.status_code == 200, "engine": self.name}
        except httpx.HTTPError:
            return {"ready": False, "engine": self.name}

    async def infer(
        self,
        *,
        task_type: str,
        payload: dict[str, Any],
        timeout_seconds: int,
    ) -> dict[str, Any]:
        if self.process is None or self.process.poll() is not None:
            raise ServingError(ErrorCode.ENGINE_CRASH, "vLLM-Omni process is not running.")

        # Allow callers to specify an engine route for audio/image/video endpoints.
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

        if resp.status_code >= 400:
            lowered = resp.text.lower()
            if "out of memory" in lowered or "oom" in lowered:
                raise ServingError(ErrorCode.OOM, "vLLM-Omni reported out-of-memory error.")
            raise ServingError(
                ErrorCode.INVALID_PAYLOAD if resp.status_code < 500 else ErrorCode.ENGINE_CRASH,
                f"vLLM-Omni returned HTTP {resp.status_code}.",
                status_code=resp.status_code,
            )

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
