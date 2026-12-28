#!/usr/bin/env bash
set -euo pipefail
root=/opt/workbench
export RUNS_DIR="${RUNS_DIR:-/opt/workbench/data/coordinator}"
export WORKBENCH_DB="${WORKBENCH_DB:-$RUNS_DIR/workbench.db}"
export ONTOLOGY_DATA="$root/data/scene-packages"
export ONTOLOGY_CUBE_COMMAND="$root/ontology/semantic-runtime/run.sh"
export ONTOLOGY_ADDR=0.0.0.0:18081
export ONTOLOGY_BASE=http://127.0.0.1:18081
export A2A_BASE_URL="${A2A_BASE_URL:-http://coordinator:18082}"
export WORKER_MODE=coordinator
: "${AGENT_INTERNAL_URL:?Set AGENT_INTERNAL_URL to the worker Agent URL}"
: "${AGENT_DISPATCH_TOKEN:?Inject the shared dispatch secret on both hosts}"
: "${DEMO_USERNAME:?Configure the same workbench login on both hosts}"
: "${DEMO_PASSWORD:?Configure the same workbench login on both hosts}"
if [[ ! -s "$WORKBENCH_DB" && "${WORKBENCH_INIT_EMPTY:-0}" != 1 ]]; then
  printf '%s\n' 'No coordinator database. Verify the volume or explicitly initialize a new workspace.' >&2
  exit 1
fi
mkdir -p "$RUNS_DIR"
test -w "$RUNS_DIR"
WORKBENCH_RUNTIME_SHA256="$("$root/.venv/bin/python" scripts/delivery_identity.py)"
export WORKBENCH_RUNTIME_SHA256
cd "$root"
pids=()
cleanup() {
  for pid in "${pids[@]}"; do kill "$pid" 2>/dev/null || true; done
}
trap cleanup EXIT
trap 'exit 143' TERM
trap 'exit 130' INT
"$root/.venv/bin/python" -m ontology &
pids+=("$!")
(
  cd "$root/agents"
  exec "$root/.venv/bin/python" -m uvicorn app.main:app --host 0.0.0.0 --port 18082
) &
pids+=("$!")
"$root/.venv/bin/python" - <<'PY'
import time
from urllib.request import ProxyHandler, build_opener
client = build_opener(ProxyHandler({}))
deadline = time.monotonic() + 90
for port in (18081, 18082):
    while True:
        try:
            with client.open(f"http://127.0.0.1:{port}/health", timeout=2):
                break
        except OSError:
            if time.monotonic() >= deadline:
                raise
            time.sleep(1)
PY
(
  cd "$root/web"
  exec node node_modules/vite/bin/vite.js preview --host 0.0.0.0 --port 7100 --strictPort
) &
pids+=("$!")
wait -n "${pids[@]}"
