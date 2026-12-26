#!/usr/bin/env bash
set -euo pipefail

# Unified Docker Buildx Bake build & optional push script for Tensorplex.
# Shared `base` and `webui` layers are resolved in-graph via docker-bake.hcl.
# When --push is set (or --cache-ref is provided), uses remote registry cache
# so subsequent rebuilds after code/UI changes hit cached CUDA/vLLM layers.

TARGET="default"
REGISTRY="ghcr.io/your-org/tensorplex"
TAG="v0.1.0"
PLATFORM="linux/amd64"
VLLM_VERSION="${VLLM_VERSION:-0.6.6.post1}"
VLLM_OMNI_PIP_SPEC="${VLLM_OMNI_PIP_SPEC:-vllm-omni}"
CACHE_REF="${CACHE_REF:-}"
PUSH=false

while [[ $# -gt 0 ]]; do
  case "$1" in
    --target) TARGET="$2"; shift 2 ;;
    --registry) REGISTRY="$2"; shift 2 ;;
    --tag) TAG="$2"; shift 2 ;;
    --platform) PLATFORM="$2"; shift 2 ;;
    --vllm-version) VLLM_VERSION="$2"; shift 2 ;;
    --vllm-omni-spec) VLLM_OMNI_PIP_SPEC="$2"; shift 2 ;;
    --cache-ref) CACHE_REF="$2"; shift 2 ;;
    --push) PUSH=true; shift ;;
    *) echo "Unknown argument: $1" >&2; exit 1 ;;
  esac
done

case "${TARGET}" in
  default|vllm|vllm-omni) ;;
  *)
    echo "ERROR: Unsupported target '${TARGET}' (expected: default | vllm | vllm-omni)" >&2
    exit 1
    ;;
esac

# Docker/GHCR requires lowercase repository names.
REGISTRY="$(printf '%s' "${REGISTRY}" | tr '[:upper:]' '[:lower:]')"

OUTPUT_FLAG=(--load)
if [[ "${PUSH}" == "true" ]]; then
  OUTPUT_FLAG=(--push)
  if [[ -z "${CACHE_REF}" ]]; then
    CACHE_REF="${REGISTRY}-cache"
  fi
fi

echo "[bake] Target=${TARGET} Registry=${REGISTRY} Tag=${TAG} Cache=${CACHE_REF:-none} Push=${PUSH}"
REGISTRY="${REGISTRY}" \
TAG="${TAG}" \
PLATFORM="${PLATFORM}" \
VLLM_VERSION="${VLLM_VERSION}" \
VLLM_OMNI_PIP_SPEC="${VLLM_OMNI_PIP_SPEC}" \
CACHE_REF="${CACHE_REF}" \
docker buildx bake \
  -f docker-bake.hcl \
  "${OUTPUT_FLAG[@]}" \
  "${TARGET}"
