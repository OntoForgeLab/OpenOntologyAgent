"""Task-scoped, atomic remote-result and materialization regression tests."""
import asyncio
import json
from types import SimpleNamespace

import pytest

from app import settings
from app.delivery_protocol import prepare_workspace
from app.remote_worker import (deliver_remote_control, execution_origin, materialize_remote_run,
                               sync_result, worker_result)
from app.store import Store


TASKS = [
    {"task_id":"sources", "name":"来源", "agent_id":"source-expert", "depends_on":[],
     "input_refs":["requirement"], "output_schema":"SourceEvidence"},
    {"task_id":"objects", "name":"对象", "agent_id":"domain-expert", "depends_on":[],
     "input_refs":["requirement"], "output_schema":"DomainContract"},
]


def remote_fixture(tmp_path, monkeypatch):
    worker_root = tmp_path / "worker"
    coordinator_root = tmp_path / "coordinator"
    monkeypatch.setattr(settings, "RUNS", worker_root)
    worker = Store(worker_root / "workbench.db")
    config = {"scene_revision":"v1", "team_snapshot":{"agents":[]}}
    run_id = worker.create_run("training", "验证两个并行远程任务", "human", config)
    worker.update_run(run_id, plan={"tasks":TASKS}, status="running")
    prepare_workspace(worker_root / run_id / "workspace", {"sources":[{"id":"s1", "name":"来源"}]})
    (worker_root / run_id / "workspace/src").mkdir(exist_ok=True)
    (worker_root / run_id / "workspace/src/app.js").write_text("baseline\n", encoding="utf-8")
    bundle = {"run":worker.get_run(run_id), "config":config, "events":worker.events(run_id),
              "artifacts":worker.artifacts(run_id), "conflicts":[]}
    coordinator = Store(coordinator_root / "workbench.db")
    coordinator.import_worker_bundle(bundle)
    prepare_workspace(coordinator_root / run_id / "workspace", {"sources":[{"id":"s1", "name":"来源"}]})
    (coordinator_root / run_id / "workspace/src").mkdir(exist_ok=True)
    (coordinator_root / run_id / "workspace/src/app.js").write_text("baseline\n", encoding="utf-8")
    return worker_root, coordinator_root, worker, coordinator, run_id


def complete_task(store, run_id, task, origin):
    task_id = task["task_id"]
    actor = task["agent_id"]
    store.save_task_state(run_id, task_id, attempt=1, status="submitted",
                          message_id="message-" + task_id, worker_origin=origin)
    store.event(run_id, "a2a_message", actor, {"task_id":task_id, "attempt":1,
                "message_id":"message-" + task_id, "direction":"request", "state":"submitted"})
    store.save_task_state(run_id, task_id, attempt=1, status="working",
                          message_id="message-" + task_id, worker_origin=origin)
    store.event(run_id, "task_started", actor, {"task_id":task_id, "attempt":1})
    reference = store.artifact(run_id, task_id, {"owner":task_id}, actor, ["public"], [])
    store.save_task_state(run_id, task_id, attempt=1, status="completed",
                          message_id="message-" + task_id, artifact_ref=reference, worker_origin=origin)
    store.event(run_id, "task_completed", actor, {"task_id":task_id, "attempt":1, "artifact_ref":reference})
    store.event(run_id, "a2a_message", actor, {"task_id":task_id, "attempt":1,
                "message_id":"message-" + task_id, "direction":"response", "state":"completed",
                "artifact_ref":reference})


def test_parallel_results_are_task_scoped_and_versions_are_remapped(tmp_path, monkeypatch):
    worker_root, coordinator_root, worker, coordinator, run_id = remote_fixture(tmp_path, monkeypatch)
    origin = execution_origin(worker, run_id)
    complete_task(worker, run_id, TASKS[0], origin)
    complete_task(worker, run_id, TASKS[1], origin)
    worker_runtime = SimpleNamespace(store=worker)
    result = worker_result(worker_runtime, run_id, "sources", 1)
    assert {row["artifact_id"] for row in result["artifacts"]} == {"sources"}
    assert {event["payload"].get("task_id") for event in result["events"]
            if event["payload"].get("task_id")} == {"sources"}
    assert result["state"]["artifact_ref"] == {"artifact_id":"sources", "version":1}

    # Force a different coordinator-local version to prove that references are mapped.
    coordinator.artifact(run_id, "sources", {"owner":"older-local"}, "platform", ["public"], [])
    monkeypatch.setattr(settings, "RUNS", coordinator_root)
    sync_result(SimpleNamespace(store=coordinator), run_id, TASKS[0], 1, result)
    state = coordinator.task_state(run_id, "sources")
    assert state["artifact_ref"] == {"artifact_id":"sources", "version":2}
    assert coordinator.latest_artifact(run_id, "sources")["content"] == {"owner":"sources"}
    assert coordinator.latest_artifact(run_id, "objects") is None
    completed = next(event for event in coordinator.events(run_id) if event["type"] == "task_completed")
    assert completed["payload"]["artifact_ref"]["version"] == 2
    before = len(coordinator.events(run_id))
    sync_result(SimpleNamespace(store=coordinator), run_id, TASKS[0], 1, result)
    assert len(coordinator.events(run_id)) == before
    assert len(coordinator.artifacts(run_id)) == 2


def test_merge_failure_rolls_back_events_artifacts_state_and_files(tmp_path, monkeypatch):
    worker_root, coordinator_root, worker, coordinator, run_id = remote_fixture(tmp_path, monkeypatch)
    origin = execution_origin(worker, run_id)
    complete_task(worker, run_id, TASKS[0], origin)
    app = worker_root / run_id / "workspace/src/app.js"
    app.write_text("worker replacement\n", encoding="utf-8")
    result = worker_result(SimpleNamespace(store=worker), run_id, "sources", 1)
    coordinator_app = coordinator_root / run_id / "workspace/src/app.js"
    before = coordinator_app.read_bytes()
    monkeypatch.setattr(settings, "RUNS", coordinator_root)
    original = coordinator._append

    def fail_during_merge(db, rid, name, actor, payload):
        if name == "task_completed":
            raise RuntimeError("injected merge failure")
        return original(db, rid, name, actor, payload)

    monkeypatch.setattr(coordinator, "_append", fail_during_merge)
    with pytest.raises(RuntimeError, match="injected merge failure"):
        sync_result(SimpleNamespace(store=coordinator), run_id, TASKS[0], 1, result)
    assert coordinator.task_state(run_id, "sources") is None
    assert coordinator.latest_artifact(run_id, "sources") is None
    assert not [event for event in coordinator.events(run_id) if event["type"] in {"task_started", "artifact_created"}]
    assert coordinator_app.read_bytes() == before
    assert not list(coordinator_app.parent.glob(".worker-result-*"))


def test_concurrent_materialization_prepares_workspace_once(tmp_path, monkeypatch):
    worker_root, _, worker, coordinator, run_id = remote_fixture(tmp_path / "materialize", monkeypatch)
    del worker  # The receiving service uses a fresh, empty database.
    receiver_root = tmp_path / "receiver"
    receiver = Store(receiver_root / "workbench.db")
    runtime = SimpleNamespace(store=receiver, materialization_locks={})
    bundle = {"format":"worker-bundle/v1", "run":coordinator.get_run(run_id),
              "config":coordinator.record("run_config", run_id), "events":coordinator.events(run_id),
              "artifacts":coordinator.artifacts(run_id), "conflicts":[],
              "snapshot":{"sources":[{"id":"s1", "name":"来源"}]}, "workspace":{}}
    calls = []

    class Client:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return None

        async def get(self, _url, headers=None):
            calls.append(headers)
            await asyncio.sleep(0.05)
            return SimpleNamespace(json=lambda:bundle, raise_for_status=lambda:None)

    monkeypatch.setattr(settings, "RUNS", receiver_root)
    monkeypatch.setattr(settings, "WORKER_MODE", "worker")
    monkeypatch.setattr(settings, "WORKER_COORDINATOR_URL", "http://coordinator.test")
    monkeypatch.setattr("app.remote_worker.httpx.AsyncClient", lambda **kwargs:Client())
    async def exercise():
        return await asyncio.gather(materialize_remote_run(runtime, run_id),
                                    materialize_remote_run(runtime, run_id))

    assert asyncio.run(exercise()) == [True, False]
    assert len(calls) == 1
    assert receiver.record("worker_materialized", run_id)["worker_id"]
    assert (receiver_root / run_id / "workspace/data/snapshot.json").is_file()


def test_remote_control_failure_is_persisted_and_retry_is_idempotent(tmp_path, monkeypatch):
    store = Store(tmp_path / "control.db")
    run_id = store.create_run("training", "验证远程控制失败恢复", "human", {
        "scene_revision":"v1", "team_snapshot":{"agents":[]}})
    runtime = SimpleNamespace(store=store, remote_control_locks={})
    monkeypatch.setattr(settings, "WORKER_MODE", "coordinator")
    monkeypatch.setattr("app.remote_worker.AGENT_TARGET", "http://worker.test")
    responses = [RuntimeError("offline"), {"ok":True}]

    class Client:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return None

        async def post(self, *_args, **_kwargs):
            outcome = responses.pop(0)
            if isinstance(outcome, Exception):
                raise outcome
            return SimpleNamespace(raise_for_status=lambda:None)

    # RuntimeError represents an unexpected transport failure and is intentionally
    # not persisted as a delivered command. Use httpx's public error for the retry path.
    import httpx
    responses[0] = httpx.ConnectError("offline")
    monkeypatch.setattr("app.remote_worker.httpx.AsyncClient", lambda **kwargs:Client())
    pending = asyncio.run(deliver_remote_control(runtime, store.save_record("remote_control", "control-test", {
        "control_id":"control-test", "run_id":run_id, "command":"pause", "operator":"local-user",
        "status":"pending", "attempts":0, "last_error":None,
    }, create=True)))
    assert pending["status"] == "pending" and pending["attempts"] == 1
    delivered = asyncio.run(deliver_remote_control(runtime, pending))
    assert delivered["status"] == "delivered" and delivered["attempts"] == 2
    assert store.record("remote_control", "control-test")["status"] == "delivered"
    assert json.dumps(store.export_replay(run_id), ensure_ascii=False).count("remote_control_delivered") == 1
