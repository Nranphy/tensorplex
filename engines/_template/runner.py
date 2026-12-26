"""Template EngineRunner for onboarding new backends (SGLang, sd.cpp, TTS/ASR)."""

from __future__ import annotations

from typing import Any

from serving.core.config import Settings
from serving.core.engine_base import EngineRunner


class TemplateRunner(EngineRunner):
    name = "template"

    async def start(self) -> None:
        # 1. Optionally download weights into self.settings.hf_home / models_dir
        # 2. Launch subprocess bound to self.settings.engine_host (127.0.0.1)
        # 3. Poll local health endpoint until ready
        raise NotImplementedError("Implement start() for your backend.")

    async def health(self) -> dict[str, Any]:
        return {"ready": False, "engine": self.name}

    async def infer(
        self,
        *,
        task_type: str,
        payload: dict[str, Any],
        timeout_seconds: int,
    ) -> dict[str, Any]:
        raise NotImplementedError("Implement infer() for your backend.")

    async def shutdown(self, grace_seconds: int = 30) -> None:
        self.terminate_subprocess(grace_seconds=grace_seconds)


def create_runner(settings: Settings) -> EngineRunner:
    return TemplateRunner(settings)
