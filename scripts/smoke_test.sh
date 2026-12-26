#!/usr/bin/env bash
set -euo pipefail

# Smoke test for a running Pod endpoint (/health, /ready, /v1/models).
# Usage:
#   API_KEY="your-key" bash scripts/smoke_test.sh http://127.0.0.1:8000

BASE_URL="${1:-http://127.0.0.1:8000}"
AUTH_HEADER=()
if [[ -n "${API_KEY:-}" ]]; then
  AUTH_HEADER=(-H "Authorization: Bearer ${API_KEY}")
fi

echo "[smoke_test] Checking ${BASE_URL}/health ..."
curl -fsS "${BASE_URL}/health"
echo ""

echo "[smoke_test] Checking ${BASE_URL}/ready ..."
curl -fsS "${BASE_URL}/ready"
echo ""

echo "[smoke_test] Checking ${BASE_URL}/v1/models ..."
curl -fsS "${AUTH_HEADER[@]}" "${BASE_URL}/v1/models"
echo ""

echo "[smoke_test] All basic checks passed."
