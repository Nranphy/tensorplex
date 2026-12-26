#!/usr/bin/env bash
set -euo pipefail

# Unified Docker Buildx Bake build & optional push script for Tensorplex.
# The shared `base` layer is resolved in-graph via docker-bake.hcl and never pushed separately.
#
# Usage:
#   bash scripts/build_and_push.sh [--target default|vllm|vllm-omni] \
#     --registry ghcr.io/your-org/tensorplex --tag v0.1.0 [--push]

TARGET="default"
REGISTRY="ghcr.io/your-org/tensorplex"
TAG="v0.1.0"
PLATFORM="linux/amd64"
VLLM_VERSION="${VLLM_VERSION:-0.6.6.post1}"
VLLM_OMNI_PIP_SPEC="${VLLM_OMNI_PIP_SPEC:-vllm-omni}"
PUSH=false

while [[ $# -gt 0 ]]; do
  case "$1" in
    --target) TARGET="$2"; shift 2 ;;
    --registry) REGISTRY="$2"; shift 2 ;;
    --tag) TAG="$2"; shift 2 ;;
    --platform) PLATFORM="$2"; shift 2 ;;
    --vllm-version) VLLM_VERSION="$2"; shift 2 ;;
    --vllm-omni-spec) VLLM_OMNI_PIP_SPEC="$2"; shift 2 ;;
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
fi

echo "[bake] Target=${TARGET} Registry=${REGISTRY} Tag=${TAG} Platform=${PLATFORM} Push=${PUSH}"
REGISTRY="${REGISTRY}" \
TAG="${TAG}" \
PLATFORM="${PLATFORM}" \
VLLM_VERSION="${VLLM_VERSION}" \
VLLM_OMNI_PIP_SPEC="${VLLM_OMNI_PIP_SPEC}" \
docker buildx bake \
  -f docker-bake.hcl \
  "${OUTPUT_FLAG[@]}" \
  "${TARGET}"
