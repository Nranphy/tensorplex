"""Environment-driven configuration for Tensorplex inference server."""

from __future__ import annotations

from functools import lru_cache
from typing import Literal

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Runtime settings loaded from environment variables (never hardcoded secrets)."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    # HTTP server
    host: str = "0.0.0.0"
    port: int = Field(default=8000, ge=1, le=65535)
    # Optional comma-separated CORS origins (e.g. "http://localhost:3000" or "*")
    cors_allow_origins: str = ""
    # Serve built-in static web UI at /ui (and redirect / -> /ui/)
    enable_web_ui: bool = True
    max_concurrency: int = Field(default=8, ge=1, le=1024)
    request_timeout_seconds: int = Field(default=300, ge=5, le=7200)
    shutdown_grace_seconds: int = Field(default=30, ge=1, le=300)

    # Engine
    engine_type: Literal["vllm", "vllm-omni"] = "vllm"
    engine_host: str = "127.0.0.1"
    engine_port: int = Field(default=8001, ge=1, le=65535)
    engine_startup_timeout_seconds: int = Field(default=600, ge=10, le=3600)
    engine_health_interval_seconds: float = Field(default=2.0, ge=0.5, le=30.0)

    # Model
    model_id: str = "Qwen/Qwen2.5-7B-Instruct"
    model_revision: str = "main"
    quantization: str = ""
    max_model_len: int = Field(default=8192, ge=128)
    gpu_memory_utilization: float = Field(default=0.90, gt=0.1, le=0.99)
    tensor_parallel_size: int = Field(default=1, ge=1, le=64)
    dtype: str = "auto"
    trust_remote_code: bool = False
    extra_engine_args: str = ""

    # Engine-specific
    omni_stage_config_path: str = ""

    # Storage & cache
    models_dir: str = "/data/models"
    output_dir: str = "/data/outputs"
    # Optional AES-256-GCM at-rest encryption for binary outputs saved in OUTPUT_DIR
    output_encryption_enabled: bool = False
    # Auto-cleanup generated files older than this age in seconds (3600 = 60 min; 0 disables cleanup)
    output_retention_seconds: int = Field(default=3600, ge=0)
    output_cleanup_interval_seconds: int = Field(default=300, ge=10, le=86400)
    # In-memory async job history retention
    job_retention_seconds: int = Field(default=3600, ge=60)
    max_job_history: int = Field(default=1000, ge=10, le=100000)
    # Max artifact size (bytes) allowed to be returned inline as Base64 when requested
    max_inline_bytes: int = Field(default=10 * 1024 * 1024, ge=0)
    hf_home: str = "/data/cache/huggingface"
    auto_download_model: bool = False
    # Optional direct download directory (e.g. /workspace/models/my-model or /tmp/models/my-model).
    # When empty and AUTO_DOWNLOAD_MODEL=true, weights are cached under HF_HOME.
    model_download_dir: str = ""
    # Optional comma-separated glob filters passed to huggingface_hub.snapshot_download
    model_allow_patterns: str = ""
    model_ignore_patterns: str = ""
    min_free_disk_gb: float = Field(default=10.0, ge=0.0)

    # Preflight
    preflight_skip: bool = False
    min_vram_gb: float = Field(default=0.0, ge=0.0)
    min_ram_gb: float = Field(default=0.0, ge=0.0)

    # Auth & security
    api_key: str = ""
    allow_unauthenticated: bool = False

    # Optional AES-256-GCM payload encryption
    payload_encryption_enabled: bool = False
    payload_encryption_kid: str = "v1"
    payload_encryption_key_b64: str = ""
    payload_encryption_previous_keys_json: str = ""

    # Logging & privacy
    log_level: str = "INFO"
    log_redact_content: bool = True
    instance_id: str = ""

    # External token (secret-injected only)
    hf_token: str = ""

    @field_validator("engine_host")
    @classmethod
    def enforce_loopback_warning(cls, value: str) -> str:
        # Keep inference engine strictly local by default.
        return value.strip() or "127.0.0.1"

    @property
    def engine_base_url(self) -> str:
        return f"http://{self.engine_host}:{self.engine_port}"

    def is_placeholder_secret(self, value: str) -> bool:
        stripped = (value or "").strip()
        return not stripped or (stripped.startswith("<") and stripped.endswith(">"))


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return cached runtime settings instance."""
    return Settings()
