#!/usr/bin/env python3
"""Download and cache Hugging Face model weights into a persistent volume directory."""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path


def download_hf_repo(
    *,
    repo_id: str,
    revision: str = "main",
    cache_dir: str = "/data/cache/huggingface",
    local_dir: str | None = None,
    allow_patterns: list[str] | None = None,
    ignore_patterns: list[str] | None = None,
    token: str | None = None,
) -> str:
    """Download a model repository via huggingface_hub without baking it into an image."""
    from huggingface_hub import snapshot_download

    Path(cache_dir).mkdir(parents=True, exist_ok=True)
    if local_dir:
        Path(local_dir).mkdir(parents=True, exist_ok=True)

    resolved_token = token or os.environ.get("HF_TOKEN") or None
    if resolved_token and resolved_token.startswith("<") and resolved_token.endswith(">"):
        resolved_token = None

    print(f"[download_model] Downloading {repo_id}@{revision} ...")
    path = snapshot_download(
        repo_id=repo_id,
        revision=revision,
        cache_dir=cache_dir,
        local_dir=local_dir,
        allow_patterns=allow_patterns,
        ignore_patterns=ignore_patterns,
        token=resolved_token,
    )
    print(f"[download_model] Ready at: {path}")
    return path


def main() -> int:
    parser = argparse.ArgumentParser(description="Download HF model weights to a persistent volume.")
    parser.add_argument("--repo-id", required=True, help="Hugging Face repo ID (e.g. Qwen/Qwen2.5-7B-Instruct)")
    parser.add_argument("--revision", default="main", help="Branch, tag, or commit hash")
    parser.add_argument("--cache-dir", default=os.environ.get("HF_HOME", "/data/cache/huggingface"))
    parser.add_argument("--local-dir", default=None, help="Optional direct output directory")
    parser.add_argument("--allow-pattern", action="append", default=None, help="Glob pattern to include")
    parser.add_argument("--ignore-pattern", action="append", default=None, help="Glob pattern to exclude")
    args = parser.parse_args()

    download_hf_repo(
        repo_id=args.repo_id,
        revision=args.revision,
        cache_dir=args.cache_dir,
        local_dir=args.local_dir,
        allow_patterns=args.allow_pattern,
        ignore_patterns=args.ignore_pattern,
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
