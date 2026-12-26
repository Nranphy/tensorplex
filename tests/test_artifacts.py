"""Unit tests for ArtifactStore: TPX1 encryption, engine isolation, and orphan TTL cleanup."""

from __future__ import annotations

import base64
import os
import time
from pathlib import Path

import pytest

from serving.core.artifacts import MAGIC, ArtifactStore
from serving.core.config import Settings
from serving.core.crypto import PayloadCipher
from serving.core.errors import ErrorCode, ServingError


def _gen_key_b64() -> str:
    return base64.b64encode(os.urandom(32)).decode("ascii")


def test_plaintext_save_load_and_engine_isolation(tmp_path: Path) -> None:
    cfg = Settings(
        engine_type="vllm-omni",
        output_dir=str(tmp_path),
        output_encryption_enabled=False,
        output_retention_seconds=3600,
    )
    store = ArtifactStore(cfg, PayloadCipher.from_settings(cfg))
    meta = store.save_bytes(b"fake-mp4-bytes", content_type="video/mp4")

    assert meta["encrypted"] is False
    assert meta["filename"].endswith(".mp4")
    assert (tmp_path / "vllm-omni").is_dir()

    data, loaded_meta = store.load_artifact(meta["artifact_id"])
    assert data == b"fake-mp4-bytes"
    assert loaded_meta["content_type"] == "video/mp4"


def test_tpx1_encrypted_artifact_roundtrip(tmp_path: Path) -> None:
    cfg = Settings(
        engine_type="vllm-omni",
        output_dir=str(tmp_path),
        output_encryption_enabled=True,
        payload_encryption_kid="v2",
        payload_encryption_key_b64=_gen_key_b64(),
    )
    store = ArtifactStore(cfg, PayloadCipher.from_settings(cfg))
    secret_video = b"\x00\x00\x00\x18ftypmp42" + os.urandom(1024)
    meta = store.save_bytes(secret_video, content_type="video/mp4")

    assert meta["encrypted"] is True

    # Raw on-disk file must start with TPX1 and NOT contain plaintext
    raw_blob, _ = store.load_artifact(meta["artifact_id"], decrypt=False)
    assert raw_blob.startswith(MAGIC)
    assert b"ftypmp42" not in raw_blob

    # Decrypted bytes match original exactly
    plain_blob, _ = store.load_artifact(meta["artifact_id"], decrypt=True)
    assert plain_blob == secret_video


def test_cleanup_expired_removes_indexed_and_orphan_files(tmp_path: Path) -> None:
    cfg = Settings(
        engine_type="vllm-omni",
        output_dir=str(tmp_path),
        output_retention_seconds=60,
    )
    store = ArtifactStore(cfg, PayloadCipher.from_settings(cfg))
    meta = store.save_bytes(b"old-data", content_type="image/png")

    orphan = store.root / "crashed_partial.tmp"
    orphan.write_bytes(b"partial")

    old_ts = time.time() - 120
    for file_path in store.root.iterdir():
        os.utime(file_path, (old_ts, old_ts))

    removed = store.cleanup_expired()
    assert removed >= 2
    assert not orphan.exists()
    assert store.list_artifacts() == []
    assert meta["artifact_id"]


def test_path_traversal_rejected(tmp_path: Path) -> None:
    cfg = Settings(engine_type="vllm-omni", output_dir=str(tmp_path))
    store = ArtifactStore(cfg, PayloadCipher.from_settings(cfg))
    with pytest.raises(ServingError) as exc:
        store.get_meta("../etc/passwd")
    assert exc.value.code == ErrorCode.INVALID_PAYLOAD
