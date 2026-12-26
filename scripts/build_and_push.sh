#!/usr/bin/env bash
set -euo pipefail

# Unified image build & optional push script for Tensorplex.
# Usage:
#   bash scripts/build_and_push.sh --target base|vllm|vllm-omni \
#     --registry ghcr.io/your-org/tensorplex --tag v0.1.0 \
#     [--base-image IMAGE] [--build-arg KEY=VAL] [--push]

TARGET=""
REGISTRY="ghcr.io/your-org/tensorplex"
TAG="v0.1.0"
BASE_IMAGE=""
PUSH=false
PLATFORM="linux/amd64"
EXTRA_BUILD_ARGS=()

while [[ $# -gt 0 ]]; do
  case "$1" in
    --target) TARGET="$2"; shift 2 ;;
    --registry) REGISTRY="$2"; shift 2 ;;
    --tag) TAG="$2"; shift 2 ;;
    --base-image) BASE_IMAGE="$2"; shift 2 ;;
    --platform) PLATFORM="$2"; shift 2 ;;
    --build-arg) EXTRA_BUILD_ARGS+=(--build-arg "$2"); shift 2 ;;
    --push) PUSH=true; shift ;;
    *) echo "Unknown argument: $1" >&2; exit 1 ;;
  esac
done

if [[ -z "${TARGET}" ]]; then
  echo "ERROR: --target is required (base | vllm | vllm-omni)" >&2
  exit 1
fi

# Docker/GHCR requires lowercase repository names.
REGISTRY="$(printf '%s' "${REGISTRY}" | tr '[:upper:]' '[:lower:]')"

case "${TARGET}" in
  base)
    DOCKERFILE="base/Dockerfile"
    IMAGE="${REGISTRY}-base:${TAG}"
    ;;
  vllm)
    DOCKERFILE="engines/vllm/Dockerfile"
    IMAGE="${REGISTRY}-vllm:${TAG}"
    ;;
  vllm-omni)
    DOCKERFILE="engines/vllm_omni/Dockerfile"
    IMAGE="${REGISTRY}-vllm-omni:${TAG}"
    ;;
  *)
    echo "ERROR: Unsupported target '${TARGET}'" >&2
    exit 1
    ;;
esac

if [[ -z "${BASE_IMAGE}" ]]; then
  BASE_IMAGE="${REGISTRY}-base:${TAG}"
fi

BUILD_ARGS=()
if [[ "${TARGET}" != "base" ]]; then
  BUILD_ARGS+=(--build-arg "BASE_IMAGE=${BASE_IMAGE}")
fi

if [[ ${#EXTRA_BUILD_ARGS[@]} -gt 0 ]]; then
  BUILD_ARGS+=("${EXTRA_BUILD_ARGS[@]}")
fi

OUTPUT_FLAG=(--load)
if [[ "${PUSH}" == "true" ]]; then
  OUTPUT_FLAG=(--push)
fi

echo "[build] Target=${TARGET} Image=${IMAGE} Base=${BASE_IMAGE} Platform=${PLATFORM} Push=${PUSH}"
docker buildx build \
  --platform "${PLATFORM}" \
  -f "${DOCKERFILE}" \
  "${BUILD_ARGS[@]}" \
  -t "${IMAGE}" \
  "${OUTPUT_FLAG[@]}" \
  .
