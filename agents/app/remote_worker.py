"""Authenticated task snapshots and result sync for two-host execution.

The coordinator owns the authoritative database. A worker materializes a local
copy, executes the role with its own model and tools, and returns only the new
execution records. Neither side opens the other side's SQLite file.
"""
import asyncio
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import tempfile
import uuid

import httpx

from . import settings
from .delivery_protocol import (AGENT_TARGET, CODE_PATHS, DISPATCH_TOKEN, local_auth,
                                prepare_workspace)

WORKSPACE_PATHS = frozenset({*CODE_PATHS, "dist/index.html"})
RUN_ID = re.compile(r"run-[a-f0-9]{12}")
MAX_WORKSPACE_FILE = 2_000_000


def dispatch_headers():
    return {"X-Agent-Dispatch": DISPATCH_TOKEN}


def workspace_payload(root):
    result = {}
    for name in sorted(WORKSPACE_PATHS):
        path = root / name
        if not path.is_file() or path.is_symlink():
            continue
        raw = path.read_bytes()
        if len(raw) > MAX_WORKSPACE_FILE:
            raise ValueError(f"工作区文件过大: {name}")
        result[name] = {"sha256": sha256(raw).hexdigest(), "text": raw.decode("utf-8")}
    return result


def stage_workspace(root, payload):
    """Validate and stage every file before the coordinator commits its database."""
    if not isinstance(payload, dict) or not set(payload) <= WORKSPACE_PATHS:
        raise ValueError("工作端返回了未声明的工作区文件")
    staged = []
    try:
        for name, item in payload.items():
            raw = item["text"].encode("utf-8")
            if len(raw) > MAX_WORKSPACE_FILE or sha256(raw).hexdigest() != item["sha256"]:
                raise ValueError(f"工作区摘要不一致: {name}")
            path = root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            descriptor, temporary = tempfile.mkstemp(prefix=".worker-result-", dir=path.parent)
            temporary = Path(temporary)
            try:
                with os.fdopen(descriptor, "wb") as stream:
                    stream.write(raw)
                    stream.flush()
                    os.fsync(stream.fileno())
            except BaseException:
                temporary.unlink(missing_ok=True)
                raise
            staged.append((temporary, path))
        return staged
    except BaseException:
        discard_workspace(staged)
        raise


def discard_workspace(staged):
    for temporary, _ in staged:
        temporary.unlink(missing_ok=True)


def commit_workspace(staged):
    for temporary, path in staged:
        os.replace(temporary, path)


def apply_workspace(root, payload):
    staged = stage_workspace(root, payload)
    try:
        commit_workspace(staged)
    finally:
        discard_workspace(staged)


def coordinator_bundle(runtime, run_id):
    run = runtime.store.get_run(run_id)
    config = dict(runtime.store.record("run_config", run_id) or {})
    config.pop("version", None)
    # ModelProfile references are resolved only in the coordinator's encrypted
    # DB. A remote worker uses its own MODEL_* environment instead.
    config.pop("model_profile", None)
    config.pop("role_model_profiles", None)
    config.pop("role_model_fallbacks", None)
    config.pop("role_model_policy", None)
    config["preview_prompts"] = False
    config["remote_execution"] = {"coordinator_run_id": run_id}
    root = settings.RUNS / run_id / "workspace"
    return {
        "format": "worker-bundle/v1",
        "run": run,
        "config": config,
        "events": runtime.store.events(run_id),
        "artifacts": runtime.store.artifacts(run_id),
        "conflicts": runtime.store.conflicts(run_id),
        "snapshot": json.loads((root / "data/snapshot.json").read_text(encoding="utf-8")),
        "workspace": workspace_payload(root),
    }


async def materialize_remote_run(runtime, run_id):
    if settings.WORKER_MODE != "worker":
        raise ValueError("仅工作端可以接收远程任务包")
    if not RUN_ID.fullmatch(run_id):
        raise KeyError(run_id)
    lock = runtime.materialization_locks.setdefault(run_id, asyncio.Lock())
    async with lock:
        if runtime.store.record("worker_materialized", run_id):
            return False
        async with httpx.AsyncClient(base_url=settings.WORKER_COORDINATOR_URL, timeout=90,
                                     auth=local_auth(), trust_env=False) as client:
            response = await client.get(f"/api/agent/worker/runs/{run_id}/bundle", headers=dispatch_headers())
            response.raise_for_status()
            bundle = response.json()
        if bundle.get("format") != "worker-bundle/v1" or bundle["run"]["id"] != run_id:
            raise ValueError("主控端任务包不匹配")
        created = runtime.store.import_worker_bundle(bundle)
        root = settings.RUNS / run_id / "workspace"
        prepare_workspace(root, bundle["snapshot"])
        apply_workspace(root, bundle["workspace"])
        runtime.store.save_record("worker_materialized", run_id, {
            "run_id":run_id, "worker_id":settings.WORKER_ID, "coordinator_run_id":run_id,
        }, create=True)
        runtime.store.event(run_id, "worker_bundle_materialized", "platform",
                            {"worker_id": settings.WORKER_ID, "coordinator_run_id": run_id})
        return created


def execution_origin(store, run_id):
    root = settings.RUNS / run_id / "workspace"
    return {
        "event_seq": max((event["seq"] for event in store.events(run_id)), default=0),
        "artifacts": {row["artifact_id"]: row["version"] for row in store.artifacts(run_id)},
        "workspace": {name:item["sha256"] for name, item in workspace_payload(root).items()},
    }


def worker_result(runtime, run_id, task_id, attempt):
    state = runtime.store.task_state(run_id, task_id)
    if not state or state.get("attempt") != attempt or not state.get("worker_origin"):
        raise KeyError(task_id)
    origin = state["worker_origin"]
    allowed = {task_id}
    if task_id == "quality":
        allowed.update(("BuildArtifact", "TestReport"))
    artifacts = [row for row in runtime.store.artifacts(run_id)
                 if row["artifact_id"] in allowed and row["version"] > origin["artifacts"].get(row["artifact_id"], 0)]
    artifact_keys = {(row["artifact_id"], row["version"]) for row in artifacts}
    candidates = [event for event in runtime.store.events(run_id) if event["seq"] > origin["event_seq"]]
    request_ids = {event["payload"].get("request_id") for event in candidates
                   if event["payload"].get("task_id") == task_id and event["payload"].get("request_id")}

    def belongs(event):
        payload = event["payload"]
        if payload.get("task_id") == task_id:
            return payload.get("attempt", attempt) == attempt
        if event["type"] == "artifact_created":
            return (payload.get("artifact_id"), payload.get("version")) in artifact_keys
        return event["type"] == "model_request_approved" and payload.get("request_id") in request_ids

    root = settings.RUNS / run_id / "workspace"
    workspace = workspace_payload(root)
    if "workspace" in origin:
        workspace = {name:item for name, item in workspace.items()
                     if origin["workspace"].get(name) != item["sha256"]}
    return {
        "format": "worker-result/v1",
        "run_id": run_id,
        "task_id": task_id,
        "attempt": attempt,
        "state": state,
        "events": [event for event in candidates if belongs(event)],
        "artifacts": artifacts,
        "workspace": workspace,
        "worker": {"id": settings.WORKER_ID, "model_name": settings.MODEL_NAME},
    }


def result_digest(result):
    body = json.dumps(result, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return sha256(body.encode("utf-8")).hexdigest()


def sync_result(runtime, run_id, task, attempt, result):
    if result.get("format") != "worker-result/v1" or (
            result.get("run_id"), result.get("task_id"), result.get("attempt")) != (run_id, task["task_id"], attempt):
        raise ValueError("工作端结果标识不匹配")
    remote = result["state"]
    if remote["status"] not in {"completed", "failed", "cancelled"}:
        raise ValueError("工作端任务尚未结束")
    task_id = task["task_id"]
    artifacts = {(row["artifact_id"], row["version"]): row for row in result["artifacts"]}
    allowed = {task_id}
    if task_id == "quality":
        allowed.update(("BuildArtifact", "TestReport"))
    if any(artifact_id not in allowed for artifact_id, _ in artifacts):
        raise ValueError("工作端返回了其他任务的产物")
    artifact_events = set()
    for event in result["events"]:
        payload = event["payload"]
        if payload.get("task_id") not in {None, task_id}:
            raise ValueError("工作端返回了其他任务的事件")
        if payload.get("task_id") == task_id and payload.get("attempt", attempt) != attempt:
            raise ValueError("工作端返回了其他尝试次数的事件")
        if event["type"] == "artifact_created":
            key = (payload.get("artifact_id"), payload.get("version"))
            if key not in artifacts:
                raise ValueError("工作端产物事件与内容不匹配")
            artifact_events.add(key)
    if artifact_events != set(artifacts):
        raise ValueError("工作端产物与事件数量不一致")
    if remote["status"] == "completed":
        reference = remote.get("artifact_ref") or {}
        if (reference.get("artifact_id"), reference.get("version")) not in artifacts:
            raise ValueError("工作端完成状态缺少对应产物")
    staged = stage_workspace(settings.RUNS / run_id / "workspace", result["workspace"])
    try:
        runtime.store.sync_worker_result(run_id, task_id, attempt, remote, result["events"],
                                         list(artifacts.values()), result["worker"], result_digest(result))
        # A retry after a database commit but before file replacement still repairs
        # the workspace; the result digest makes the database merge idempotent.
        commit_workspace(staged)
    finally:
        discard_workspace(staged)


async def fetch_result(client, runtime, run_id, task, attempt):
    response = await client.get(f"/api/agent/worker/runs/{run_id}/result",
                                params={"task_id":task["task_id"], "attempt":attempt}, headers=dispatch_headers())
    response.raise_for_status()
    sync_result(runtime, run_id, task, attempt, response.json())


async def deliver_remote_control(runtime, record):
    """Make one safe delivery attempt; only an exception type enters the audit log."""
    updated = {key:value for key, value in record.items() if key != "version"}
    updated["attempts"] = record.get("attempts", 0) + 1
    try:
        async with httpx.AsyncClient(base_url=AGENT_TARGET, timeout=30, auth=local_auth(), trust_env=False) as client:
            response = await client.post(f"/api/agent/worker/runs/{record['run_id']}/{record['command']}",
                                         json={"operator":record["operator"]}, headers=dispatch_headers())
            response.raise_for_status()
        updated.update(status="delivered", last_error=None)
    except (httpx.HTTPError, ValueError) as exc:
        updated.update(status="pending", last_error=type(exc).__name__)
    saved = runtime.store.save_record("remote_control", record["control_id"], updated,
                                      expected_version=record["version"])
    if saved["status"] == "pending":
        runtime.store.event(record["run_id"], "remote_control_pending", "platform", {
            "control_id":record["control_id"], "command":record["command"],
            "attempts":saved["attempts"], "error":saved["last_error"],
        })
    else:
        runtime.store.event(record["run_id"], "remote_control_delivered", "platform", {
            "control_id":record["control_id"], "command":record["command"], "attempts":saved["attempts"],
        })
    return saved


async def control_remote(runtime, run_id, command, operator="local-user"):
    if settings.WORKER_MODE != "coordinator":
        return {"status":"local", "command":command}
    lock = runtime.remote_control_locks.setdefault(run_id, asyncio.Lock())
    async with lock:
        pending = [row for row in runtime.store.records("remote_control")
                   if row.get("run_id") == run_id and row.get("status") == "pending"]
        record = next((row for row in pending if row["command"] == command), None)
        for stale in pending:
            if stale["command"] == command:
                continue
            runtime.store.save_record("remote_control", stale["control_id"], {
                **{key:value for key, value in stale.items() if key != "version"}, "status":"superseded",
            }, expected_version=stale["version"])
        if record is None:
            control_id = "control-" + uuid.uuid4().hex
            record = runtime.store.save_record("remote_control", control_id, {
                "control_id":control_id, "run_id":run_id, "command":command,
                "operator":operator, "status":"pending", "attempts":0, "last_error":None,
            }, create=True)
        return await deliver_remote_control(runtime, record)


async def retry_remote_control(runtime, control_id):
    """Retry a persisted command forever with capped backoff until superseded or delivered."""
    while True:
        record = runtime.store.record("remote_control", control_id)
        if not record or record.get("status") != "pending":
            return
        await asyncio.sleep(min(30, 2 ** min(record.get("attempts", 1), 5)))
        lock = runtime.remote_control_locks.setdefault(record["run_id"], asyncio.Lock())
        async with lock:
            record = runtime.store.record("remote_control", control_id)
            if not record or record.get("status") != "pending":
                return
            await deliver_remote_control(runtime, record)
