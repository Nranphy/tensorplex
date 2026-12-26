"""Artifact storage for binary outputs (video/image/audio) with optional encryption & TTL cleanup.

Files are stored per engine under `<OUTPUT_DIR>/<engine_type>/`. When
`OUTPUT_ENCRYPTION_ENABLED=true`, files are persisted using the compact `TPX1`
AES-256-GCM binary format (no Base64 bloat):

    [4B magic: b"TPX1"] [2B big-endian header_len] [UTF-8 JSON header] [AES-GCM ciphertext+tag]
"""

from __future__ import annotations

import asyncio
import base64
import json
import logging
import mimetypes
import struct
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from uuid import uuid4

from serving.core.config import Settings
from serving.core.crypto import PayloadCipher
from serving.core.errors import ErrorCode, ServingError
from serving.core.logging import log_ops

logger = logging.getLogger(__name__)

MAGIC = b"TPX1"
_HEADER_LEN_STRUCT = struct.Struct(">H")
_META_SUFFIX = ".meta.json"

_EXT_MAP: dict[str, str] = {
    "video/mp4": ".mp4",
    "video/webm": ".webm",
    "video/quicktime": ".mov",
    "image/png": ".png",
    "image/jpeg": ".jpg",
    "image/webp": ".webp",
    "image/gif": ".gif",
    "audio/wav": ".wav",
    "audio/x-wav": ".wav",
    "audio/mpeg": ".mp3",
    "audio/mp4": ".m4a",
    "audio/ogg": ".ogg",
    "audio/flac": ".flac",
    "application/octet-stream": ".bin",
}


def _guess_extension(content_type: str, filename: str | None = None) -> str:
    if filename:
        suffix = Path(filename).suffix
        if suffix and len(suffix) <= 10:
            return suffix.lower()
    mime = (content_type or "application/octet-stream").split(";", 1)[0].strip().lower()
    if mime in _EXT_MAP:
        return _EXT_MAP[mime]
    guessed = mimetypes.guess_extension(mime)
    return guessed or ".bin"


def _validate_artifact_id(artifact_id: str) -> str:
    """Reject path traversal or malformed artifact IDs."""
    cleaned = (artifact_id or "").strip()
    if not cleaned or "/" in cleaned or "\\" in cleaned or ".." in cleaned:
        raise ServingError(ErrorCode.INVALID_PAYLOAD, "Invalid artifact_id.")
    return cleaned


class ArtifactStore:
    """Manages generated binary outputs with optional AES-256-GCM encryption and TTL cleanup."""

    def __init__(self, settings: Settings, cipher: PayloadCipher) -> None:
        self.settings = settings
        self.cipher = cipher
        # Isolate outputs per engine under <OUTPUT_DIR>/<engine_type>/
        self.root = Path(settings.output_dir) / settings.engine_type
        self._cleanup_task: asyncio.Task[None] | None = None

    def ensure_dir(self) -> None:
        self.root.mkdir(parents=True, exist_ok=True)

    def _meta_path(self, artifact_id: str) -> Path:
        return self.root / f"{artifact_id}{_META_SUFFIX}"

    def _resolve_child(self, filename: str) -> Path:
        resolved = (self.root / filename).resolve()
        root_resolved = self.root.resolve()
        if root_resolved not in resolved.parents:
            raise ServingError(ErrorCode.INVALID_PAYLOAD, "Artifact path escapes output directory.")
        return resolved

    def save_bytes(
        self,
        data: bytes,
        *,
        content_type: str = "application/octet-stream",
        filename: str | None = None,
        return_base64: bool = False,
    ) -> dict[str, Any]:
        """Persist binary content to disk (optionally encrypted) and return standard metadata."""
        self.ensure_dir()
        artifact_id = uuid4().hex
        mime = (content_type or "application/octet-stream").split(";", 1)[0].strip()
        ext = _guess_extension(mime, filename)
        encrypt_at_rest = bool(self.settings.output_encryption_enabled and self.cipher.enabled)

        stored_name = f"{artifact_id}{ext}.enc" if encrypt_at_rest else f"{artifact_id}{ext}"
        target = self._resolve_child(stored_name)

        if encrypt_at_rest:
            kid, nonce, ciphertext = self.cipher.encrypt_bytes(data)
            header = json.dumps(
                {
                    "kid": kid,
                    "alg": "AES-256-GCM",
                    "nonce": base64.b64encode(nonce).decode("ascii"),
                    "content_type": mime,
                    "ext": ext,
                },
                ensure_ascii=False,
            ).encode("utf-8")
            blob = MAGIC + _HEADER_LEN_STRUCT.pack(len(header)) + header + ciphertext
            target.write_bytes(blob)
            stored_size = len(blob)
        else:
            target.write_bytes(data)
            stored_size = len(data)

        created_ts = time.time()
        retention = self.settings.output_retention_seconds
        expires_at = (
            datetime.fromtimestamp(created_ts + retention, tz=timezone.utc).isoformat()
            if retention > 0
            else None
        )

        meta: dict[str, Any] = {
            "artifact_id": artifact_id,
            "stored_name": stored_name,
            "filename": f"{artifact_id}{ext}",
            "content_type": mime,
            "size_bytes": len(data),
            "stored_size_bytes": stored_size,
            "encrypted": encrypt_at_rest,
            "created_at": datetime.fromtimestamp(created_ts, tz=timezone.utc).isoformat(),
            "expires_at": expires_at,
            "url": f"/v1/files/{artifact_id}",
        }
        self._meta_path(artifact_id).write_text(json.dumps(meta, ensure_ascii=False), encoding="utf-8")

        log_ops(
            logger,
            logging.INFO,
            "Artifact saved",
            artifact_id=artifact_id,
            content_type=mime,
            size_bytes=len(data),
            encrypted=encrypt_at_rest,
        )

        result = {k: v for k, v in meta.items() if k != "stored_name"}
        if return_base64 and len(data) <= self.settings.max_inline_bytes:
            result["data_b64"] = base64.b64encode(data).decode("ascii")
        return result

    async def save_bytes_async(
        self,
        data: bytes,
        *,
        content_type: str = "application/octet-stream",
        filename: str | None = None,
        return_base64: bool = False,
    ) -> dict[str, Any]:
        """Offload blocking disk + encryption I/O off the asyncio event loop."""
        return await asyncio.to_thread(
            self.save_bytes,
            data,
            content_type=content_type,
            filename=filename,
            return_base64=return_base64,
        )

    def get_meta(self, artifact_id: str) -> dict[str, Any]:
        aid = _validate_artifact_id(artifact_id)
        meta_file = self._meta_path(aid)
        if not meta_file.is_file():
            raise ServingError(ErrorCode.JOB_NOT_FOUND, f"Artifact '{aid}' not found.")
        return json.loads(meta_file.read_text(encoding="utf-8"))

    def get_file_path(self, artifact_id: str) -> tuple[Path, dict[str, Any]]:
        """Resolve artifact path on disk for zero-copy streaming via FileResponse."""
        meta = self.get_meta(artifact_id)
        target = self._resolve_child(str(meta["stored_name"]))
        if not target.is_file():
            raise ServingError(ErrorCode.JOB_NOT_FOUND, f"Artifact file '{artifact_id}' missing on disk.")
        return target, meta

    def load_artifact(self, artifact_id: str, *, decrypt: bool = True) -> tuple[bytes, dict[str, Any]]:
        """Read artifact bytes from disk; decrypts on the fly when encrypted and decrypt=True."""
        target, meta = self.get_file_path(artifact_id)
        raw = target.read_bytes()
        if meta.get("encrypted") and decrypt:
            if not raw.startswith(MAGIC) or len(raw) < len(MAGIC) + _HEADER_LEN_STRUCT.size:
                raise ServingError(ErrorCode.DECRYPT_FAILED, "Corrupted encrypted artifact header.")
            offset = len(MAGIC)
            (header_len,) = _HEADER_LEN_STRUCT.unpack_from(raw, offset)
            offset += _HEADER_LEN_STRUCT.size
            header_end = offset + header_len
            if header_end > len(raw):
                raise ServingError(ErrorCode.DECRYPT_FAILED, "Truncated encrypted artifact header.")
            header = json.loads(raw[offset:header_end].decode("utf-8"))
            ciphertext = raw[header_end:]
            nonce = base64.b64decode(header["nonce"], validate=True)
            plaintext = self.cipher.decrypt_bytes(kid=str(header["kid"]), nonce=nonce, ciphertext=ciphertext)
            return plaintext, meta

        return raw, meta

    async def load_artifact_async(
        self,
        artifact_id: str,
        *,
        decrypt: bool = True,
    ) -> tuple[bytes, dict[str, Any]]:
        """Offload blocking disk read + decryption off the asyncio event loop."""
        return await asyncio.to_thread(self.load_artifact, artifact_id, decrypt=decrypt)

    def list_artifacts(self) -> list[dict[str, Any]]:
        """Return metadata for all non-expired artifacts currently on disk."""
        if not self.root.exists():
            return []
        self.cleanup_expired()
        items: list[dict[str, Any]] = []
        for meta_file in sorted(self.root.glob(f"*{_META_SUFFIX}")):
            try:
                meta = json.loads(meta_file.read_text(encoding="utf-8"))
                items.append({k: v for k, v in meta.items() if k != "stored_name"})
            except Exception:
                continue
        return items

    async def list_artifacts_async(self) -> list[dict[str, Any]]:
        return await asyncio.to_thread(self.list_artifacts)

    def delete_artifact(self, artifact_id: str) -> dict[str, Any]:
        meta = self.get_meta(artifact_id)
        target = self._resolve_child(str(meta["stored_name"]))
        if target.exists():
            target.unlink(missing_ok=True)
        self._meta_path(meta["artifact_id"]).unlink(missing_ok=True)
        log_ops(logger, logging.INFO, "Artifact deleted", artifact_id=meta["artifact_id"])
        return {"deleted": True, "artifact_id": meta["artifact_id"]}

    async def delete_artifact_async(self, artifact_id: str) -> dict[str, Any]:
        return await asyncio.to_thread(self.delete_artifact, artifact_id)

    def cleanup_expired(self) -> int:
        """Delete expired artifacts and any orphan files older than OUTPUT_RETENTION_SECONDS."""
        retention = self.settings.output_retention_seconds
        if retention <= 0 or not self.root.exists():
            return 0
        cutoff = time.time() - retention
        removed = 0

        # 1. Remove expired indexed artifacts (meta + target file)
        for meta_file in list(self.root.glob(f"*{_META_SUFFIX}")):
            try:
                meta = json.loads(meta_file.read_text(encoding="utf-8"))
                target = self._resolve_child(str(meta["stored_name"]))
                mtime = target.stat().st_mtime if target.exists() else meta_file.stat().st_mtime
                if mtime < cutoff:
                    target.unlink(missing_ok=True)
                    meta_file.unlink(missing_ok=True)
                    removed += 1
            except Exception:
                # Corrupted or unreadable metadata older than retention
                try:
                    if meta_file.stat().st_mtime < cutoff:
                        meta_file.unlink(missing_ok=True)
                        removed += 1
                except OSError:
                    pass

        # 2. Sweep any expired orphan files left behind by interrupted writes or crashes
        for entry in list(self.root.rglob("*")):
            if not entry.is_file() or entry.name.endswith(_META_SUFFIX):
                continue
            try:
                if entry.stat().st_mtime < cutoff:
                    entry.unlink(missing_ok=True)
                    removed += 1
            except OSError:
                continue

        if removed:
            log_ops(
                logger,
                logging.INFO,
                "Expired artifacts cleaned up",
                removed_count=removed,
                retention_seconds=retention,
            )
        return removed

    async def _cleanup_loop(self) -> None:
        interval = max(10, self.settings.output_cleanup_interval_seconds)
        while True:
            await asyncio.sleep(interval)
            try:
                await asyncio.to_thread(self.cleanup_expired)
            except Exception:
                logger.exception("Artifact cleanup loop error")

    def start_cleanup_loop(self) -> None:
        if self.settings.output_retention_seconds <= 0:
            return
        if self._cleanup_task is None or self._cleanup_task.done():
            self._cleanup_task = asyncio.create_task(self._cleanup_loop())

    async def stop_cleanup_loop(self) -> None:
        task = self._cleanup_task
        if task and not task.done():
            task.cancel()
            try:
                await task
            except asyncio.CancelledError:
                pass
        self._cleanup_task = None
