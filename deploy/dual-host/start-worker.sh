#!/usr/bin/env bash
set -euo pipefail
root=/opt/workbench
export RUNS_DIR="${RUNS_DIR:-/opt/workbench/data/worker}"
export WORKBENCH_DB="${WORKBENCH_DB:-$RUNS_DIR/workbench.db}"
export WORKER_MODE=worker
export AGENT_INTERNAL_URL=http://127.0.0.1:18082
export A2A_BASE_URL="${A2A_BASE_URL:-http://worker:18082}"
: "${WORKER_COORDINATOR_URL:?Set WORKER_COORDINATOR_URL to the coordinator Agent URL}"
: "${ONTOLOGY_BASE:?Set ONTOLOGY_BASE to the coordinator ontology URL}"
: "${AGENT_DISPATCH_TOKEN:?Inject the same dispatch secret as the coordinator}"
: "${DEMO_USERNAME:?Use the coordinator login for authenticated task bundles}"
: "${DEMO_PASSWORD:?Use the coordinator login for authenticated task bundles}"
: "${MODEL_BASE_URL:?Configure the worker-local model gateway}"
: "${MODEL_NAME:?Configure the worker-local model name}"
mkdir -p "$RUNS_DIR"
test -w "$RUNS_DIR"
WORKBENCH_RUNTIME_SHA256="$("$root/.venv/bin/python" scripts/delivery_identity.py)"
export WORKBENCH_RUNTIME_SHA256
cd "$root/agents"
exec "$root/.venv/bin/python" -m uvicorn app.main:app --host 0.0.0.0 --port 18082
