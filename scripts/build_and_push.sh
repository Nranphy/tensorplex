#!/usr/bin/env bash
set -euo pipefail

# Build & optional push script for the unified Tensorplex image via Docker Buildx Bake.
# Usage:
#   bash scripts/build_and_push.sh --registry ghcr.io/your-org/tensorplex --tag v0.1.0 [--push]

REGISTRY="ghcr.io/your-org/tensorplex"
TAG="v0.1.0"
PLATFORM="linux/amd64"
VLLM_PIP_SPEC="${VLLM_PIP_SPEC:-vllm==0.34.0}"
VLLM_OMNI_PIP_SPEC="${VLLM_OMNI_PIP_SPEC:-vllm-omni==0.34.0}"
CACHE_REF="${CACHE_REF:-}"
PUSH=false

while [[ $# -gt 0 ]]; do
  case "$1" in
    --registry) REGISTRY="$2"; shift 2 ;;
    --tag) TAG="$2"; shift 2 ;;
    --platform) PLATFORM="$2"; shift 2 ;;
    --vllm-spec) VLLM_PIP_SPEC="$2"; shift 2 ;;
    --vllm-omni-spec) VLLM_OMNI_PIP_SPEC="$2"; shift 2 ;;
    --cache-ref) CACHE_REF="$2"; shift 2 ;;
    --push) PUSH=true; shift ;;
    *) echo "Unknown argument: $1" >&2; exit 1 ;;
  esac
done

# Docker/GHCR requires lowercase repository names.
REGISTRY="$(printf '%s' "${REGISTRY}" | tr '[:upper:]' '[:lower:]')"

OUTPUT_ARGS=(--load)
if [[ "${PUSH}" == "true" ]]; then
  OUTPUT_ARGS=(--set "tensorplex.output=type=registry,compression=zstd,oci-mediatypes=true")
  if [[ -z "${CACHE_REF}" ]]; then
    CACHE_REF="${REGISTRY}-cache"
  fi
fi

echo "[bake] Image=${REGISTRY}:${TAG} Platform=${PLATFORM} Cache=${CACHE_REF:-none} Push=${PUSH}"
REGISTRY="${REGISTRY}" \
TAG="${TAG}" \
PLATFORM="${PLATFORM}" \
VLLM_PIP_SPEC="${VLLM_PIP_SPEC}" \
VLLM_OMNI_PIP_SPEC="${VLLM_OMNI_PIP_SPEC}" \
CACHE_REF="${CACHE_REF}" \
docker buildx bake \
  -f docker-bake.hcl \
  "${OUTPUT_ARGS[@]}" \
  default
