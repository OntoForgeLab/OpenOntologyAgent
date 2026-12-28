#!/usr/bin/env bash
set -euo pipefail
# 按入口自身定位，保证从服务工作目录启动时也能找到 Python 和 Ossie。
RUNTIME_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
export SEMANTIC_PYTHON="${RUNTIME_ROOT}/.venv/bin/python"
export OSSIE_SOURCE_DIR="${RUNTIME_ROOT}/ossie"
export CUBEJS_DEV_MODE=false
exec node "${RUNTIME_ROOT}/engine.cjs"
