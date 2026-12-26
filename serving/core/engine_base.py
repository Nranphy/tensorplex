"""Abstract inference engine runner interface, shared HTTP subprocess helpers, and loader."""

from __future__ import annotations

import asyncio
import importlib
import logging
import os
import subprocess
import time
from abc import ABC, abstractmethod
from collections.abc import Callable
from typing import Any

import httpx

from serving.core.config import Settings
from serving.core.errors import ErrorCode, ServingError
from serving.core.logging import log_ops

logger = logging.getLogger(__name__)


class EngineRunner(ABC):
    """Base contract for every inference backend under `engines/<name>/runner.py`."""

    name: str = "base"

    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.process: subprocess.Popen[str] | None = None
        self.artifact_store: Any | None = None
        self.model_path: str = settings.model_id

    def attach_artifact_store(self, store: Any) -> None:
        """Attach shared ArtifactStore for persisting binary outputs."""
        self.artifact_store = store

    def set_model_path(self, resolved_path: str) -> None:
        """Set the resolved local path or repo ID to load without mutating global Settings."""
        self.model_path = resolved_path

    @abstractmethod
    async def start(self) -> None:
        """Start the local inference engine subprocess and wait until ready."""

    @abstractmethod
    async def health(self) -> dict[str, Any]:
        """Return engine health status dictionary (must include 'ready': bool)."""

    @abstractmethod
    async def infer(
        self,
        *,
        task_type: str,
        payload: dict[str, Any],
        timeout_seconds: int,
        on_progress: Callable[[dict[str, Any]], None] | None = None,
    ) -> dict[str, Any]:
        """Execute a single inference call against the local engine."""

    @abstractmethod
    async def shutdown(self, grace_seconds: int = 30) -> None:
        """Gracefully terminate the engine subprocess and release resources."""

    def build_subprocess_env(self) -> dict[str, str]:
        """Build child process environment with cache paths and optional HF_TOKEN."""
        env = os.environ.copy()
        env["HF_HOME"] = self.settings.hf_home
        if not self.settings.is_placeholder_secret(self.settings.hf_token):
            env["HF_TOKEN"] = self.settings.hf_token
        return env

    def assert_running(self) -> None:
        """Raise ENGINE_CRASH if the local subprocess is not alive."""
        if self.process is None or self.process.poll() is not None:
            raise ServingError(ErrorCode.ENGINE_CRASH, f"{self.name} engine process is not running.")

    async def wait_until_http_ready(self, health_path: str = "/health") -> None:
        """Poll local engine HTTP health endpoint until 200 OK or startup timeout (0 = unlimited)."""
        startup_timeout = self.settings.engine_startup_timeout_seconds
        deadline = (time.monotonic() + startup_timeout) if startup_timeout > 0 else None
        url = f"{self.settings.engine_base_url}{health_path}"
        async with httpx.AsyncClient(timeout=5.0) as client:
            while deadline is None or time.monotonic() < deadline:
                if self.process is not None and self.process.poll() is not None:
                    raise ServingError(
                        ErrorCode.ENGINE_CRASH,
                        f"{self.name} subprocess exited prematurely with code {self.process.returncode}.",
                    )
                try:
                    resp = await client.get(url)
                    if resp.status_code == 200:
                        log_ops(logger, logging.INFO, "Inference engine ready", engine=self.name)
                        return
                except httpx.HTTPError:
                    pass
                await asyncio.sleep(self.settings.engine_health_interval_seconds)

        self.terminate_subprocess(grace_seconds=10)
        raise ServingError(
            ErrorCode.TIMEOUT,
            f"{self.name} failed to become ready within {startup_timeout}s.",
        )

    async def probe_http_health(self, health_path: str = "/health") -> dict[str, Any]:
        """Check whether the local engine subprocess is alive and responding 200 OK."""
        if self.process is None or self.process.poll() is not None:
            return {"ready": False, "engine": self.name, "reason": "process_not_running"}
        try:
            async with httpx.AsyncClient(timeout=3.0) as client:
                resp = await client.get(f"{self.settings.engine_base_url}{health_path}")
                return {"ready": resp.status_code == 200, "engine": self.name}
        except httpx.HTTPError:
            return {"ready": False, "engine": self.name}

    def raise_for_engine_http_error(self, resp: httpx.Response) -> None:
        """Convert HTTP 4xx/5xx responses from the local engine into canonical ServingError."""
        if resp.status_code < 400:
            return
        lowered = resp.text.lower()
        if "out of memory" in lowered or "oom" in lowered:
            raise ServingError(ErrorCode.OOM, f"{self.name} reported out-of-memory error.")
        raise ServingError(
            ErrorCode.INVALID_PAYLOAD if resp.status_code < 500 else ErrorCode.ENGINE_CRASH,
            f"{self.name} returned HTTP {resp.status_code}.",
            status_code=resp.status_code,
        )

    def terminate_subprocess(self, grace_seconds: int = 30) -> None:
        """Send SIGTERM, wait up to grace_seconds, then SIGKILL."""
        proc = self.process
        if proc is None or proc.poll() is not None:
            return
        proc.terminate()
        try:
            proc.wait(timeout=grace_seconds)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait(timeout=10)


_ENGINE_MODULE_MAP: dict[str, str] = {
    "vllm": "engines.vllm.runner",
    "vllm-omni": "engines.vllm_omni.runner",
}


def load_engine_runner(settings: Settings) -> EngineRunner:
    """Dynamically load the configured EngineRunner subclass."""
    module_path = _ENGINE_MODULE_MAP.get(settings.engine_type)
    if not module_path:
        raise ServingError(
            ErrorCode.PREFLIGHT_FAILED,
            f"Unsupported ENGINE_TYPE: '{settings.engine_type}'.",
        )
    try:
        module = importlib.import_module(module_path)
    except ImportError as exc:
        raise ServingError(
            ErrorCode.PREFLIGHT_FAILED,
            f"Engine module '{module_path}' not found in this image.",
        ) from exc

    factory = getattr(module, "create_runner", None)
    if not callable(factory):
        raise ServingError(
            ErrorCode.PREFLIGHT_FAILED,
            f"Engine module '{module_path}' must expose create_runner(settings).",
        )
    return factory(settings)
