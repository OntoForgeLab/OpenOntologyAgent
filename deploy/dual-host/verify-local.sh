#!/usr/bin/env bash
# Run coordinator/worker acceptance on one host with isolated SQLite and workspaces.
set -euo pipefail
root="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
output="${1:?Usage: verify-local.sh NEW_OUTPUT_DIRECTORY}"
if [[ -e "$output" ]]; then
  printf '%s\n' "Output already exists: $output" >&2
  exit 2
fi
export CHECK_COORDINATOR_PORT="${CHECK_COORDINATOR_PORT:-18082}"
export CHECK_WORKER_PORT="${CHECK_WORKER_PORT:-18182}"
"$root/.venv/bin/python" - <<'PYPORT'
import os, socket
with socket.socket() as coordinator, socket.socket() as worker:
    coordinator.bind(("127.0.0.1", int(os.environ["CHECK_COORDINATOR_PORT"])))
    worker.bind(("127.0.0.1", int(os.environ["CHECK_WORKER_PORT"])))
PYPORT
mkdir -p "$output"/{coordinator,worker,evidence}
output="$(cd "$output" && pwd)"
export PYTHONPATH="$root/agents"
export WORKBENCH_EVIDENCE_DIR="$output/evidence"
export WORKBENCH_RUNTIME_SHA256="$("$root/.venv/bin/python" "$root/scripts/delivery_identity.py")"
export ONTOLOGY_BASE="${ONTOLOGY_BASE:-http://127.0.0.1:18081}"
AGENT_DISPATCH_TOKEN="$("$root/.venv/bin/python" -c 'import secrets; print(secrets.token_urlsafe(32))')"
export AGENT_DISPATCH_TOKEN
export DEMO_USERNAME=acceptance
DEMO_PASSWORD="$("$root/.venv/bin/python" -c 'import secrets; print(secrets.token_urlsafe(24))')"
export DEMO_PASSWORD
export MODEL_BASE_URL=https://example.invalid/v1
export MODEL_NAME=model
export MODEL_API_KEY=
export RUNS_DIR="$output/coordinator"
export WORKBENCH_DB="$RUNS_DIR/workbench.db"
export WORKER_MODE=coordinator
export WORKER_ID=coordinator-local-a
export AGENT_INTERNAL_URL=http://127.0.0.1:$CHECK_WORKER_PORT
export A2A_BASE_URL=http://127.0.0.1:$CHECK_COORDINATOR_PORT
pids=()
cleanup() {
  for pid in "${pids[@]}"; do kill "$pid" 2>/dev/null || true; done
  for pid in "${pids[@]}"; do wait "$pid" 2>/dev/null || true; done
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM
cd "$root"
.venv/bin/python -m uvicorn app.main:app --host 127.0.0.1 --port "$CHECK_COORDINATOR_PORT" --log-level warning &
pids+=("$!")
env RUNS_DIR="$output/worker" WORKBENCH_DB="$output/worker/workbench.db" \
  WORKER_MODE=worker WORKER_ID=worker-local-b \
  WORKER_COORDINATOR_URL=http://127.0.0.1:$CHECK_COORDINATOR_PORT \
  AGENT_INTERNAL_URL=http://127.0.0.1:$CHECK_WORKER_PORT A2A_BASE_URL=http://127.0.0.1:$CHECK_WORKER_PORT \
  .venv/bin/python -m uvicorn app.main:app --host 127.0.0.1 --port "$CHECK_WORKER_PORT" --log-level warning &
pids+=("$!")
.venv/bin/python - <<'PY'
import os, time
from urllib.request import ProxyHandler, build_opener
client = build_opener(ProxyHandler({}))
deadline = time.monotonic() + 30
for port in (os.environ["CHECK_COORDINATOR_PORT"], os.environ["CHECK_WORKER_PORT"]):
    while True:
        try:
            with client.open(f"http://127.0.0.1:{port}/health", timeout=1) as response:
                if response.status != 200:
                    raise RuntimeError(f" unhealthy Agent on {port}")
                break
        except OSError:
            if time.monotonic() >= deadline:
                raise
            time.sleep(0.1)
PY
.venv/bin/python deploy/dual-host/verify-dual-host.py
