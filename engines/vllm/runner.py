"""vLLM subprocess runner binding strictly to 127.0.0.1 (OpenAI-compatible backend)."""

from __future__ import annotations

import logging
import shlex
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

import httpx

from serving.core.config import Settings
from serving.core.engine_base import EngineRunner
from serving.core.errors import ErrorCode, ServingError
from serving.core.logging import log_ops

logger = logging.getLogger(__name__)


class VLLMRunner(EngineRunner):
    """Manages a local `vllm.entrypoints.openai.api_server` subprocess."""

    name = "vllm"

    def _build_command(self) -> list[str]:
        s = self.settings
        cmd = [
            sys.executable,
            "-m",
            "vllm.entrypoints.openai.api_server",
            "--model",
            self.model_path,
            "--served-model-name",
            s.model_id,
            "--host",
            s.engine_host,
            "--port",
            str(s.engine_port),
            "--max-model-len",
            str(s.max_model_len),
            "--gpu-memory-utilization",
            str(s.gpu_memory_utilization),
            "--tensor-parallel-size",
            str(s.tensor_parallel_size),
            "--dtype",
            s.dtype,
            "--download-dir",
            s.hf_home,
        ]
        if s.model_revision and s.model_revision != "main" and not Path(self.model_path).exists():
            cmd.extend(["--revision", s.model_revision])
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
            "Launching local vLLM subprocess",
            engine=self.name,
            model_id=self.settings.model_id,
            engine_host=self.settings.engine_host,
            engine_port=self.settings.engine_port,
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
        on_progress: Callable[[dict[str, Any]], None] | None = None,
    ) -> dict[str, Any]:
        _ = on_progress
        self.assert_running()
        endpoint = "/v1/completions" if task_type == "completion" else "/v1/chat/completions"

        body = dict(payload)
        body.setdefault("model", self.settings.model_id)

        url = f"{self.settings.engine_base_url}{endpoint}"
        httpx_timeout = float(timeout_seconds) if timeout_seconds > 0 else None
        try:
            async with httpx.AsyncClient(timeout=httpx_timeout) as client:
                resp = await client.post(url, json=body)
        except httpx.TimeoutException as exc:
            raise ServingError(ErrorCode.TIMEOUT, "vLLM request timed out.", retryable=True) from exc
        except httpx.HTTPError as exc:
            raise ServingError(ErrorCode.ENGINE_CRASH, "Failed to reach local vLLM server.", retryable=True) from exc

        self.raise_for_engine_http_error(resp)
        return resp.json()

    async def shutdown(self, grace_seconds: int = 30) -> None:
        self.terminate_subprocess(grace_seconds=grace_seconds)


def create_runner(settings: Settings) -> EngineRunner:
    return VLLMRunner(settings)
