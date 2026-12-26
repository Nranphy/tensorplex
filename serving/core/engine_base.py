"""Abstract inference engine runner interface and dynamic loader."""

from __future__ import annotations

import importlib
import subprocess
from abc import ABC, abstractmethod
from typing import Any

from serving.core.config import Settings
from serving.core.errors import ErrorCode, ServingError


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
    ) -> dict[str, Any]:
        """Execute a single inference call against the local engine."""

    @abstractmethod
    async def shutdown(self, grace_seconds: int = 30) -> None:
        """Gracefully terminate the engine subprocess and release resources."""

    def terminate_subprocess(self, grace_seconds: int = 30) -> None:
        """Helper to send SIGTERM, wait up to grace_seconds, then SIGKILL."""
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
            f"Engine module '{module_path}' not found in this image. "
            f"Use the matching engine Dockerfile for '{settings.engine_type}'.",
        ) from exc

    factory = getattr(module, "create_runner", None)
    if not callable(factory):
        raise ServingError(
            ErrorCode.PREFLIGHT_FAILED,
            f"Engine module '{module_path}' must expose create_runner(settings).",
        )
    return factory(settings)
