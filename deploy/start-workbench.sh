#!/usr/bin/env bash
set -euo pipefail
root=/opt/workbench
export RUNS_DIR="/opt/workbench/data/workbench"
export WORKBENCH_DB="$RUNS_DIR/workbench.db"
export ONTOLOGY_DATA="$root/data/scene-packages"
export ONTOLOGY_CUBE_COMMAND="$root/ontology/semantic-runtime/run.sh"
export ONTOLOGY_ADDR=127.0.0.1:18081
export ONTOLOGY_BASE=http://127.0.0.1:18081
export A2A_BASE_URL=http://127.0.0.1:18082
trap 'exit 143' TERM
trap 'exit 130' INT
cd "$root"
: "${DEMO_USERNAME:?Configure a workbench login}"
: "${DEMO_PASSWORD:?Configure a workbench password}"
if [[ ! -s "$WORKBENCH_DB" && "${WORKBENCH_INIT_EMPTY:-0}" != 1 ]]; then
  printf '%s\n' 'No existing workbench database. Verify the PVC mount or explicitly initialize an empty workspace.' >&2
  exit 1
fi
test -w "$RUNS_DIR"
WORKBENCH_RUNTIME_SHA256="$("$root/.venv/bin/python" scripts/delivery_identity.py)"
export WORKBENCH_RUNTIME_SHA256
echo "workbench runtime $WORKBENCH_RUNTIME_SHA256"
pids=()
cleanup() {
  for pid in "${pids[@]}"; do
    kill "$pid" 2>/dev/null || true
  done
}
trap cleanup EXIT
"$root/.venv/bin/python" -m ontology &
pids+=("$!")
(
  cd "$root/agents"
  exec "$root/.venv/bin/python" -m uvicorn app.main:app --host 127.0.0.1 --port 18082
) &
pids+=("$!")
"$root/.venv/bin/python" - <<'PY'
import time
from urllib.request import ProxyHandler, build_opener
from urllib.error import URLError
client = build_opener(ProxyHandler({}))
deadline = time.monotonic() + 90
for port in (18081, 18082):
    while True:
        try:
            with client.open(f"http://127.0.0.1:{port}/health", timeout=2):
                break
        except (URLError, TimeoutError):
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
