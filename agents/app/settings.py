import os
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
RUNS = Path(os.getenv("RUNS_DIR", ROOT / "data/workbench"))
BASELINE = ROOT / "templates"
EVIDENCE = Path(os.getenv("WORKBENCH_EVIDENCE_DIR", ROOT / "examples"))
ONTOLOGY_BASE = os.getenv("ONTOLOGY_BASE", "http://127.0.0.1:18081")
MODEL_BASE_URL = os.getenv("MODEL_BASE_URL") or "https://gateway.example.invalid/v1"
MODEL_NAME = os.getenv("MODEL_NAME", "model")
MODEL_API_KEY = os.getenv("MODEL_API_KEY", "")
A2A_BASE_URL = os.getenv("A2A_BASE_URL", "http://127.0.0.1:18082")
WORKER_MODE = os.getenv("WORKER_MODE", "standalone")
if WORKER_MODE not in {"standalone", "coordinator", "worker"}:
    raise ValueError("WORKER_MODE 必须是 standalone、coordinator 或 worker")
WORKER_COORDINATOR_URL = os.getenv("WORKER_COORDINATOR_URL", "").rstrip("/")
WORKER_ID = os.getenv("WORKER_ID") or os.uname().nodename
if WORKER_MODE == "worker" and not WORKER_COORDINATOR_URL:
    raise ValueError("工作端必须配置 WORKER_COORDINATOR_URL")
RUNS.mkdir(parents=True, exist_ok=True)
