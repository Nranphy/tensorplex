"""vLLM subprocess runner binding strictly to 127.0.0.1 (OpenAI-compatible backend)."""

from __future__ import annotations

import asyncio
import logging
import os
import shlex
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
        env = os.environ.copy()
        env["HF_HOME"] = self.settings.hf_home
        if not self.settings.is_placeholder_secret(self.settings.hf_token):
            env["HF_TOKEN"] = self.settings.hf_token

        log_ops(
            logger,
            logging.INFO,
            "Launching local vLLM subprocess",
            engine=self.name,
            model_id=self.settings.model_id,
            engine_host=self.settings.engine_host,
            engine_port=self.settings.engine_port,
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
                        f"vLLM subprocess exited prematurely with code {self.process.returncode}.",
                    )
                try:
                    resp = await client.get(url)
                    if resp.status_code == 200:
                        log_ops(logger, logging.INFO, "vLLM engine ready", engine=self.name)
                        return
                except httpx.HTTPError:
                    pass
                await asyncio.sleep(self.settings.engine_health_interval_seconds)

        self.terminate_subprocess(grace_seconds=10)
        raise ServingError(
            ErrorCode.TIMEOUT,
            f"vLLM engine failed to become ready within {self.settings.engine_startup_timeout_seconds}s.",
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
            raise ServingError(ErrorCode.ENGINE_CRASH, "vLLM engine process is not running.")

        if task_type == "completion":
            endpoint = "/v1/completions"
        else:
            endpoint = "/v1/chat/completions"

        body = dict(payload)
        body.setdefault("model", self.settings.model_id)

        url = f"{self.settings.engine_base_url}{endpoint}"
        try:
            async with httpx.AsyncClient(timeout=float(timeout_seconds)) as client:
                resp = await client.post(url, json=body)
        except httpx.TimeoutException as exc:
            raise ServingError(ErrorCode.TIMEOUT, "vLLM request timed out.", retryable=True) from exc
        except httpx.HTTPError as exc:
            raise ServingError(ErrorCode.ENGINE_CRASH, "Failed to reach local vLLM server.", retryable=True) from exc

        if resp.status_code >= 400:
            lowered = resp.text.lower()
            if "out of memory" in lowered or "oom" in lowered:
                raise ServingError(ErrorCode.OOM, "vLLM reported out-of-memory error.")
            raise ServingError(
                ErrorCode.INVALID_PAYLOAD if resp.status_code < 500 else ErrorCode.ENGINE_CRASH,
                f"vLLM returned HTTP {resp.status_code}.",
                status_code=resp.status_code,
            )
        return resp.json()

    async def shutdown(self, grace_seconds: int = 30) -> None:
        self.terminate_subprocess(grace_seconds=grace_seconds)


def create_runner(settings: Settings) -> EngineRunner:
    return VLLMRunner(settings)
