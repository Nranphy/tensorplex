"""Startup preflight checks: CUDA/VRAM, RAM, disk space, and directory writability."""

from __future__ import annotations

import logging
import os
import shutil
import subprocess
from dataclasses import dataclass, field
from pathlib import Path

import psutil

from serving.core.config import Settings
from serving.core.errors import ErrorCode, ServingError
from serving.core.logging import log_ops

logger = logging.getLogger(__name__)


@dataclass
class PreflightReport:
    gpu_count: int = 0
    gpu_names: list[str] = field(default_factory=list)
    total_vram_gb: float = 0.0
    free_vram_gb: float = 0.0
    ram_total_gb: float = 0.0
    ram_available_gb: float = 0.0
    disk_free_gb: float = 0.0
    warnings: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, object]:
        return {
            "gpu_count": self.gpu_count,
            "gpu_names": self.gpu_names,
            "total_vram_gb": round(self.total_vram_gb, 2),
            "free_vram_gb": round(self.free_vram_gb, 2),
            "ram_total_gb": round(self.ram_total_gb, 2),
            "ram_available_gb": round(self.ram_available_gb, 2),
            "disk_free_gb": round(self.disk_free_gb, 2),
            "warnings": self.warnings,
        }


def query_gpu_info() -> tuple[int, list[str], float, float]:
    """Query GPU count, names, total VRAM (GB), and free VRAM (GB) via nvidia-smi."""
    nvidia_smi = shutil.which("nvidia-smi")
    if not nvidia_smi:
        return 0, [], 0.0, 0.0
    try:
        proc = subprocess.run(
            [
                nvidia_smi,
                "--query-gpu=name,memory.total,memory.free",
                "--format=csv,noheader,nounits",
            ],
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )
        if proc.returncode != 0 or not proc.stdout.strip():
            return 0, [], 0.0, 0.0
        names: list[str] = []
        total_mb = 0.0
        free_mb = 0.0
        for line in proc.stdout.strip().splitlines():
            parts = [p.strip() for p in line.split(",")]
            if len(parts) >= 3:
                names.append(parts[0])
                total_mb += float(parts[1])
                free_mb += float(parts[2])
        return len(names), names, total_mb / 1024.0, free_mb / 1024.0
    except Exception:
        return 0, [], 0.0, 0.0


def run_preflight(settings: Settings) -> PreflightReport:
    """Validate host resources and directories before starting the inference engine."""
    report = PreflightReport()

    if settings.preflight_skip:
        report.warnings.append("Preflight checks skipped (PREFLIGHT_SKIP=true).")
        log_ops(logger, logging.WARNING, "Preflight checks skipped")
        return report

    # Ensure cache/output/download directories exist
    dirs_to_check: list[str] = [settings.models_dir, settings.output_dir, settings.hf_home]
    if settings.model_download_dir.strip():
        dirs_to_check.append(settings.model_download_dir.strip())

    for path_str in dirs_to_check:
        path = Path(path_str)
        try:
            path.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            raise ServingError(
                ErrorCode.PREFLIGHT_FAILED,
                f"Cannot create required directory '{path_str}': {exc}",
            ) from exc

    # Disk space check across every distinct filesystem/mount point used by storage paths
    checked_devices: set[int] = set()
    min_free_gb: float | None = None
    for path_str in dirs_to_check:
        st_dev = os.stat(path_str).st_dev
        if st_dev in checked_devices:
            continue
        checked_devices.add(st_dev)
        free_gb = shutil.disk_usage(path_str).free / (1024 ** 3)
        min_free_gb = free_gb if min_free_gb is None else min(min_free_gb, free_gb)
        if settings.min_free_disk_gb > 0 and free_gb < settings.min_free_disk_gb:
            raise ServingError(
                ErrorCode.STORAGE_FULL,
                f"Free disk space on '{path_str}' ({free_gb:.1f} GB) is below "
                f"MIN_FREE_DISK_GB ({settings.min_free_disk_gb:.1f} GB).",
            )
    report.disk_free_gb = min_free_gb or 0.0

    # RAM check
    vm = psutil.virtual_memory()
    report.ram_total_gb = vm.total / (1024 ** 3)
    report.ram_available_gb = vm.available / (1024 ** 3)
    if settings.min_ram_gb > 0 and report.ram_total_gb < settings.min_ram_gb:
        raise ServingError(
            ErrorCode.PREFLIGHT_FAILED,
            f"System RAM ({report.ram_total_gb:.1f} GB) is below MIN_RAM_GB ({settings.min_ram_gb:.1f} GB).",
        )

    # GPU check
    gpu_count, gpu_names, total_vram, free_vram = query_gpu_info()
    report.gpu_count = gpu_count
    report.gpu_names = gpu_names
    report.total_vram_gb = total_vram
    report.free_vram_gb = free_vram

    if gpu_count == 0:
        msg = "No NVIDIA GPU detected via nvidia-smi."
        if settings.min_vram_gb > 0:
            raise ServingError(ErrorCode.PREFLIGHT_FAILED, msg)
        report.warnings.append(msg)
    elif settings.min_vram_gb > 0 and total_vram < settings.min_vram_gb:
        raise ServingError(
            ErrorCode.PREFLIGHT_FAILED,
            f"Total VRAM ({total_vram:.1f} GB) is below MIN_VRAM_GB ({settings.min_vram_gb:.1f} GB).",
        )

    # Remind about loopback binding
    if settings.engine_host not in ("127.0.0.1", "localhost", "::1"):
        report.warnings.append(
            f"ENGINE_HOST is '{settings.engine_host}'. Keep it bound to 127.0.0.1 to isolate the inference engine."
        )

    # Ensure HF_HOME is propagated
    os.environ.setdefault("HF_HOME", settings.hf_home)

    log_ops(
        logger,
        logging.INFO,
        "Preflight completed",
        engine=settings.engine_type,
        **report.to_dict(),
    )
    return report
