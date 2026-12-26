"""Unified request/response/job schemas for Tensorplex inference API."""

from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum
from typing import Any, Literal
from uuid import uuid4

from pydantic import BaseModel, Field


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


class JobStatus(str, Enum):
    QUEUED = "queued"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    CANCELLED = "cancelled"


class EncryptedEnvelope(BaseModel):
    """Application-layer AES-256-GCM encrypted payload envelope."""

    kid: str = Field(..., min_length=1, max_length=64, description="Key identifier for rotation")
    alg: Literal["AES-256-GCM"] = "AES-256-GCM"
    nonce: str = Field(..., min_length=1, description="Base64-encoded 12-byte GCM nonce")
    ciphertext: str = Field(..., min_length=1, description="Base64-encoded ciphertext + tag")
    aad: str | None = Field(default=None, description="Optional Base64-encoded associated data")


class InferenceRequest(BaseModel):
    """Standardized inference request across engines and deployment modes."""

    task_id: str = Field(default_factory=lambda: uuid4().hex)
    task_type: Literal["chat", "completion", "omni", "generic"] = "generic"
    payload: dict[str, Any] = Field(default_factory=dict)
    timeout_seconds: int | None = Field(default=None, ge=0)
    metadata: dict[str, Any] = Field(default_factory=dict)


class InferenceErrorBody(BaseModel):
    code: str
    message: str
    retryable: bool = False
    details: dict[str, Any] = Field(default_factory=dict)


class InferenceResponse(BaseModel):
    """Standardized inference response envelope."""

    task_id: str
    status: JobStatus = JobStatus.SUCCEEDED
    engine: str
    latency_ms: float | None = None
    output: dict[str, Any] | None = None
    error: InferenceErrorBody | None = None
    timestamp: str = Field(default_factory=utc_now_iso)


class JobCreateRequest(BaseModel):
    """Request body for submitting a long-running async job."""

    task_type: Literal["chat", "completion", "omni", "generic"] = "generic"
    payload: dict[str, Any] = Field(default_factory=dict)
    timeout_seconds: int | None = Field(default=None, ge=0)
    metadata: dict[str, Any] = Field(default_factory=dict)


class JobRecord(BaseModel):
    """Public representation of an async job."""

    job_id: str
    task_type: str
    status: JobStatus
    engine: str
    created_at: str = Field(default_factory=utc_now_iso)
    updated_at: str = Field(default_factory=utc_now_iso)
    started_at: str | None = None
    finished_at: str | None = None
    latency_ms: float | None = None
    progress: dict[str, Any] | None = None
    output: dict[str, Any] | None = None
    error: InferenceErrorBody | None = None
