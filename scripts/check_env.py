#!/usr/bin/env python3
"""Quick diagnostic script for GPU, VRAM, RAM, disk, and cache paths."""

from __future__ import annotations

import json
import os
import shutil
import sys

from serving.core.preflight import query_gpu_info


def main() -> int:
    gpu_count, gpu_names, total_vram_gb, free_vram_gb = query_gpu_info()
    models_dir = os.environ.get("MODELS_DIR", "/data/models")
    target = models_dir if os.path.exists(models_dir) else "."
    disk = shutil.disk_usage(target)

    info = {
        "python": sys.version.split()[0],
        "gpu_count": gpu_count,
        "gpu_names": gpu_names,
        "vram_total_gb": round(total_vram_gb, 2),
        "vram_free_gb": round(free_vram_gb, 2),
        "disk_path_checked": os.path.abspath(target),
        "disk_free_gb": round(disk.free / (1024 ** 3), 2),
        "hf_home": os.environ.get("HF_HOME", "/data/cache/huggingface"),
        "models_dir": models_dir,
        "engine_type": os.environ.get("ENGINE_TYPE", "vllm"),
    }
    print(json.dumps(info, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
