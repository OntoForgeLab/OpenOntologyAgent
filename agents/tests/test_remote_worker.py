"""Two real Agent processes, separate SQLite DBs and separate workspaces."""
import asyncio
from contextlib import contextmanager
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import time
import urllib.request

import httpx
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import threading
import pytest

from app import delivery_protocol as protocol, settings
from app.delivery_contract import Registry
from app.delivery_runtime import DeliveryRuntime
from app.remote_worker import coordinator_bundle
from app.store import Store


def free_port():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def wait_health(port, process):
    deadline = time.monotonic() + 20
    while time.monotonic() < deadline:
        if process.poll() is not None:
            raise RuntimeError(f"Agent process exited with {process.returncode}")
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{port}/health", timeout=1) as response:
                if response.status == 200:
                    return
        except OSError:
            time.sleep(0.1)
    raise RuntimeError("Agent process did not become healthy")


@contextmanager
def agent_process(root, port, **extra):
    env = {
        **os.environ,
        "PYTHONPATH": str(Path(__file__).resolve().parents[1]),
        "RUNS_DIR": str(root),
        "WORKBENCH_DB": str(root / "workbench.db"),
        "AGENT_DISPATCH_TOKEN": "dual-host-test-token",
        "A2A_BASE_URL": f"http://127.0.0.1:{port}",
        "AGENT_INTERNAL_URL": f"http://127.0.0.1:{port}",
        "MODEL_BASE_URL": "https://example.invalid/v1",
        "MODEL_NAME": "worker-local-model",
        "MODEL_API_KEY": "worker-secret-must-not-leave-host",
        "WORKBENCH_RUNTIME_SHA256": "dual-host-test",
        **extra,
    }
    env.pop("DEMO_USERNAME", None)
    env.pop("DEMO_PASSWORD", None)
    process = subprocess.Popen([sys.executable, "-m", "uvicorn", "app.main:app",
                                "--host", "127.0.0.1", "--port", str(port),
                                "--log-level", "warning"], env=env,
                               stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    failed = True
    try:
        wait_health(port, process)
        yield process
        failed = False
    finally:
        process.terminate()
        try:
            stdout, stderr = process.communicate(timeout=10)
        except subprocess.TimeoutExpired:
            process.kill()
            stdout, stderr = process.communicate(timeout=5)
        if failed:
            print(stdout.decode(errors="replace"), file=sys.stderr)
            print(stderr.decode(errors="replace"), file=sys.stderr)


def make_run(root, registry, requirement, task_id="sources"):
    store = Store(root / "workbench.db")
    agents = registry.members(store.record("team", "team-shelter-allocation")["agent_ids"])
    config = {"team_snapshot":{"agents":agents}, "scene_revision":"pinned", "scene_id":"training",
              "scene_kind":"shelter-allocation", "scene_name":"双机演练", "adaptive":task_id == "requirements",
              "model_profile":{"id":"coordinator-only", "version":1,
                               "name":"主控模型", "model_name":"coordinator-model"}}
    rid = store.create_run("training", requirement, "human", config)
    # Build a matching plan through the normal planner, then retain the task used
    # by this transport integration test.
    full_plan = DeliveryRuntime(store, registry, protocol.PublicTools(store)).plan(
        "shelter-allocation", requirement, agents)
    plan = {"tasks":[next(task for task in full_plan["tasks"] if task["task_id"] == task_id)]}
    store.update_run(rid, plan=plan, status="running")
    protocol.prepare_workspace(root / rid / "workspace", {"sources":[{"id":"s1", "name":"双机公告"}]})
    return store, rid, plan["tasks"][0]


def test_two_process_worker_executes_and_coordinator_merges_evidence(tmp_path, monkeypatch):
    coordinator_root = tmp_path / "coordinator-runs"
    worker_root = tmp_path / "worker-runs"
    coordinator_root.mkdir()
    worker_root.mkdir()
    monkeypatch.setattr(settings, "RUNS", coordinator_root)
    monkeypatch.setattr(settings, "WORKER_MODE", "coordinator")
    monkeypatch.setattr("app.delivery_runtime.DISPATCH_TOKEN", "dual-host-test-token")
    monkeypatch.setattr("app.remote_worker.DISPATCH_TOKEN", "dual-host-test-token")
    coordinator = Store(coordinator_root / "workbench.db")
    registry = Registry(coordinator)
    registry.seed()
    store, rid, task = make_run(coordinator_root, registry, "核对双机来源")
    runtime = DeliveryRuntime(store, registry, protocol.PublicTools(store))
    assert coordinator_bundle(runtime,rid)["run"]["id"] == rid
    a_port, b_port = free_port(), free_port()
    worker_url = f"http://127.0.0.1:{b_port}"
    coordinator_url = f"http://127.0.0.1:{a_port}"

    async def exercise():
        with agent_process(coordinator_root, a_port, WORKER_MODE="coordinator",
                           AGENT_INTERNAL_URL=worker_url), agent_process(
                worker_root, b_port, WORKER_MODE="worker", WORKER_ID="worker-b",
                WORKER_COORDINATOR_URL=coordinator_url):
            async with httpx.AsyncClient(base_url=worker_url, timeout=30, trust_env=False) as client:
                # The coordinator lifespan quite correctly pauses pre-existing
                # interrupted runs; this test dispatches a fresh active assignment.
                store.update_run(rid,status="running")
                denied = await client.get(f"{coordinator_url}/api/agent/worker/runs/{rid}/bundle")
                assert denied.status_code == 403
                bundle = await client.get(f"{coordinator_url}/api/agent/worker/runs/{rid}/bundle",
                                          headers={"X-Agent-Dispatch":"dual-host-test-token"})
                assert bundle.is_success, bundle.text
                await runtime.send(client, rid, task)
                state = store.task_state(rid, "sources")
                assert state["status"] == "completed"
                assert state["remote_sync"]["worker_id"] == "worker-b"
                assert store.latest_artifact(rid, "sources")["content"]["sources"] == [
                    {"id":"s1", "name":"双机公告"}]
                synced = next(event for event in store.events(rid) if event["type"] == "worker_result_synced")
                assert synced["payload"]["worker_id"] == "worker-b"
                assert synced["payload"]["model_name"] == "worker-local-model"
                worker_store = Store(worker_root / "workbench.db")
                assert worker_store.path != store.path
                assert any(event["type"] == "task_started" for event in worker_store.events(rid))
                assert any(event["type"] == "worker_bundle_materialized" for event in worker_store.events(rid))
                assert "model_profile" not in worker_store.record("run_config", rid)
                assert "worker-secret-must-not-leave-host" not in json.dumps(store.export_replay(rid), ensure_ascii=False)
                # The same A2A message is idempotent and cannot start a second worker.
                message = {"messageId":state["message_id"], "kind":"message", "role":"user",
                           "parts":[{"kind":"text", "text":task["name"]}],
                           "metadata":{"runId":rid, "taskId":"sources", "attempt":1}}
                envelope = {"jsonrpc":"2.0", "id":"repeat", "method":"message/send", "params":{"message":message}}
                repeated = await client.post(f"/a2a/{task['agent_id']}", json=envelope,
                                             headers={"X-Agent-Dispatch":"dual-host-test-token"})
                assert repeated.json()["result"]["status"]["state"] == "completed"
                assert sum(event["type"] == "task_started" for event in worker_store.events(rid)) == 1

                # Pause/resume crosses both processes. A preverified build lets
                # the no-model fixture finish normally after the source task.
                pause_store, pause_id, pause_task = make_run(coordinator_root, registry, "暂停并恢复双机任务")
                pause_store.artifact(pause_id,"BuildArtifact",{
                    "ok":True,"demo_url":"/dual-host-check","source_revision":"dual-host-test"},
                    "tester",["public"])
                card = await client.get(f"/a2a/{pause_task['agent_id']}/.well-known/agent-card.json",
                                        params={"run_id":pause_id})
                assert card.is_success, card.text
                message["metadata"]["runId"] = pause_id
                message["messageId"] = "pause-remote-worker"
                sent = await client.post(f"/a2a/{pause_task['agent_id']}", json=envelope,
                                         headers={"X-Agent-Dispatch":"dual-host-test-token"})
                assert sent.json()["result"]["status"]["state"] == "submitted"
                paused = await client.post(f"{coordinator_url}/api/agent/runs/{pause_id}/pause")
                assert paused.is_success, paused.text
                remote = await client.post(f"/a2a/{pause_task['agent_id']}", json={
                    "jsonrpc":"2.0", "id":"paused", "method":"tasks/get", "params":{"id":pause_id+":sources:1"}})
                assert remote.json()["result"]["metadata"] == {"runStatus":"paused","executionState":"paused"}
                resumed = await client.post(f"{coordinator_url}/api/agent/runs/{pause_id}/resume")
                assert resumed.is_success, resumed.text
                for _ in range(100):
                    if pause_store.run_status(pause_id) == "completed":
                        break
                    await asyncio.sleep(0.1)
                assert pause_store.run_status(pause_id) == "completed"
                assert pause_store.task_state(pause_id,"sources")["remote_sync"]["worker_id"] == "worker-b"

                # Materialize another task, then cancel it through the coordinator.
                _, cancel_id, cancel_task = make_run(coordinator_root, registry, "取消双机任务")
                card = await client.get(f"/a2a/{cancel_task['agent_id']}/.well-known/agent-card.json", params={"run_id":cancel_id})
                assert card.is_success, card.text
                message["metadata"]["runId"] = cancel_id
                message["messageId"] = "cancel-remote-worker"
                sent = await client.post(f"/a2a/{task['agent_id']}", json=envelope,
                                         headers={"X-Agent-Dispatch":"dual-host-test-token"})
                assert sent.json()["result"]["status"]["state"] == "submitted"
                cancelled = await client.post(f"{coordinator_url}/api/agent/runs/{cancel_id}/cancel",
                                              params={"reason":"双机取消验收"})
                assert cancelled.is_success, cancelled.text
                remote = await client.post(f"/a2a/{cancel_task['agent_id']}", json={
                    "jsonrpc":"2.0", "id":"get", "method":"tasks/get", "params":{"id":cancel_id+":sources:1"}})
                assert remote.json()["result"]["metadata"]["runStatus"] == "cancelled"
                assert Store(coordinator_root / "workbench.db").run_status(cancel_id) == "cancelled"

    asyncio.run(exercise())


def test_remote_cancel_stops_a_blocked_in_flight_model_attempt(tmp_path, monkeypatch):
    coordinator_root = tmp_path / "cancel-coordinator"
    worker_root = tmp_path / "cancel-worker"
    coordinator_root.mkdir()
    worker_root.mkdir()
    monkeypatch.setattr(settings, "RUNS", coordinator_root)
    monkeypatch.setattr(settings, "WORKER_MODE", "coordinator")
    monkeypatch.setattr("app.delivery_runtime.DISPATCH_TOKEN", "dual-host-test-token")
    monkeypatch.setattr("app.remote_worker.DISPATCH_TOKEN", "dual-host-test-token")
    coordinator = Store(coordinator_root / "workbench.db")
    registry = Registry(coordinator)
    registry.seed()
    store, rid, task = make_run(coordinator_root, registry, "取消正在推理的远程任务", task_id="requirements")
    runtime = DeliveryRuntime(store, registry, protocol.PublicTools(store))
    started = threading.Event()
    release = threading.Event()

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_POST(self):
            self.rfile.read(int(self.headers["Content-Length"]))
            started.set()
            release.wait(15)
            content = json.dumps({"tasks":["核对需求"], "acceptance":["保留证据"],
                                  "source_first":False, "review":False})
            body = json.dumps({"id":"blocked", "object":"chat.completion", "created":0, "model":"model",
                               "choices":[{"index":0, "finish_reason":"stop",
                                           "message":{"role":"assistant", "content":content}}]}).encode()
            try:
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
            except BrokenPipeError:
                pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    a_port, b_port = free_port(), free_port()
    worker_url = f"http://127.0.0.1:{b_port}"
    coordinator_url = f"http://127.0.0.1:{a_port}"

    async def exercise():
        with agent_process(coordinator_root, a_port, WORKER_MODE="coordinator",
                           AGENT_INTERNAL_URL=worker_url), agent_process(
                worker_root, b_port, WORKER_MODE="worker", WORKER_ID="blocked-worker",
                WORKER_COORDINATOR_URL=coordinator_url,
                MODEL_BASE_URL=f"http://127.0.0.1:{server.server_port}/v1"):
            async with httpx.AsyncClient(base_url=worker_url, timeout=30, trust_env=False) as client:
                # Coordinator lifespan pauses pre-existing work; dispatch a fresh active assignment.
                store.update_run(rid, status="running")
                sending = asyncio.create_task(runtime.send(client, rid, task))
                assert await asyncio.to_thread(started.wait, 10)
                cancelled = await client.post(f"{coordinator_url}/api/agent/runs/{rid}/cancel",
                                              params={"reason":"验证在途取消"})
                assert cancelled.is_success, cancelled.text
                assert cancelled.json()["remote_control"]["status"] == "delivered"
                with pytest.raises(RuntimeError, match="cancelled"):
                    await sending
                release.set()
                await asyncio.sleep(0.2)
                worker_store = Store(worker_root / "workbench.db")
                assert worker_store.task_state(rid, "requirements")["status"] == "cancelled"
                assert not [event for event in worker_store.events(rid) if event["type"] == "task_completed"]
                assert store.task_state(rid, "requirements")["status"] == "cancelled"
                assert not [event for event in store.events(rid) if event["type"] == "task_completed"]

    try:
        asyncio.run(exercise())
    finally:
        release.set()
        server.shutdown()
        thread.join(5)
