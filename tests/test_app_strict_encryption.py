"""Integration tests for FastAPI strict encryption mode, malformed JSON, and /health privacy."""

from __future__ import annotations

import base64
import os
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient

from serving.app import create_app
from serving.core.artifacts import MAGIC
from serving.core.config import Settings
from serving.core.crypto import PayloadCipher
from serving.core.engine_base import EngineRunner
from serving.core.errors import ErrorCode
from serving.core.schemas import EncryptedEnvelope


class _DummyRunner(EngineRunner):
    name = "vllm-omni"

    async def start(self) -> None:
        return None

    async def health(self) -> dict[str, Any]:
        return {"ready": True, "engine": self.name}

    async def infer(
        self,
        *,
        task_type: str,
        payload: dict[str, Any],
        timeout_seconds: int,
    ) -> dict[str, Any]:
        if payload.get("_endpoint") == "/v1/videos" and self.artifact_store is not None:
            art = await self.artifact_store.save_bytes_async(
                b"dummy-video-bytes",
                content_type="video/mp4",
            )
            return {"type": "artifact", "artifact": art, "artifacts": [art]}
        return {"choices": [{"message": {"content": "ok"}}]}

    async def shutdown(self, grace_seconds: int = 30) -> None:
        return None


def _strict_settings(tmp_path: Path) -> Settings:
    return Settings(
        engine_type="vllm-omni",
        model_id="demo/model",
        api_key="test-token-123",
        allow_unauthenticated=False,
        preflight_skip=True,
        enable_web_ui=False,
        output_dir=str(tmp_path),
        payload_encryption_enabled=True,
        output_encryption_enabled=True,
        payload_encryption_kid="v1",
        payload_encryption_key_b64=base64.b64encode(os.urandom(32)).decode("ascii"),
    )


def test_strict_encryption_rejects_plaintext_and_protects_files(tmp_path: Path) -> None:
    cfg = _strict_settings(tmp_path)
    cipher = PayloadCipher.from_settings(cfg)
    app = create_app(cfg, runner=_DummyRunner(cfg))
    headers = {"Authorization": "Bearer test-token-123"}

    with TestClient(app) as client:
        # 1. /health must expose non-secret flags and never leak secrets
        health = client.get("/health")
        assert health.status_code == 200
        h_json = health.json()
        assert h_json["payload_encryption_enabled"] is True
        assert h_json["output_encryption_enabled"] is True
        assert h_json["payload_encryption_kid"] == "v1"
        assert cfg.api_key not in health.text
        assert cfg.payload_encryption_key_b64 not in health.text

        # 2. Malformed JSON returns canonical 400 ERR_INVALID_PAYLOAD
        bad = client.post("/v1/infer", headers=headers, content=b"{bad-json")
        assert bad.status_code == 400
        assert bad.json()["error"]["code"] == ErrorCode.INVALID_PAYLOAD.value

        # 3. Plaintext endpoints rejected in strict encryption mode
        for path, body in (
            ("/v1/chat/completions", {"messages": [{"role": "user", "content": "hi"}]}),
            ("/v1/completions", {"prompt": "hi"}),
            ("/v1/infer", {"task_type": "chat", "payload": {"messages": []}}),
            ("/v1/jobs", {"task_type": "omni", "payload": {"_endpoint": "/v1/videos"}}),
        ):
            r = client.post(path, headers=headers, json=body)
            assert r.status_code == 400
            assert r.json()["error"]["code"] == ErrorCode.INVALID_PAYLOAD.value

        # 4. Encrypted /v1/infer succeeds and returns encrypted envelope
        env = cipher.encrypt_dict(
            {"task_type": "omni", "payload": {"_endpoint": "/v1/videos", "prompt": "secret"}}
        )
        ok = client.post("/v1/infer", headers=headers, json=env.model_dump())
        assert ok.status_code == 200
        decrypted = cipher.decrypt_dict(EncryptedEnvelope(**ok.json()))
        artifact_id = decrypted["output"]["artifacts"][0]["artifact_id"]

        # 5. /v1/files/{id}?decrypt=true is rejected; default returns raw TPX1 ciphertext
        denied = client.get(f"/v1/files/{artifact_id}?decrypt=true", headers=headers)
        assert denied.status_code == 400

        enc_resp = client.get(f"/v1/files/{artifact_id}", headers=headers)
        assert enc_resp.status_code == 200
        assert enc_resp.headers["x-artifact-encrypted"] == "true"
        assert enc_resp.content.startswith(MAGIC)
        assert b"dummy-video-bytes" not in enc_resp.content
