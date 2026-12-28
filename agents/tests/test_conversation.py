"""Conversation tests use a fake gateway, local ASGI and a pinned synthetic scene."""
import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, Mock

import httpx
import pytest
from fastapi.testclient import TestClient

from app.delivery_contract import Registry
from app.delivery_runtime import DeliveryRuntime
from app.schemas import RunCreate
from app.store import Store


@pytest.fixture
def workbench(tmp_path, monkeypatch):
    from app import main

    store = Store(tmp_path / "workbench.db")
    registry = Registry(store)
    registry.seed()
    profile = {"id":"bound", "version":2, "name":"模型", "model_name":"fake"}
    profiles = SimpleNamespace(default_ref=Mock(return_value=profile), resolve=Mock(return_value={"api_key":"hidden"}),
                               routing_refs=Mock(return_value={}))
    runtime = DeliveryRuntime(store, registry, None, model_profiles=profiles)
    scene = {"id":"service-recovery", "kind":"service-recovery", "revision":"published-1",
             "data_snapshot":"data-1", "team_id":"team-service-recovery"}
    runtime.get_snapshot = AsyncMock(return_value={"scene":scene})
    gateway = MagicMock()
    complete = AsyncMock(return_value="根据设计记录，下一步可以核对来源。")
    gateway.return_value.__enter__.return_value.complete = complete
    schedule = Mock(side_effect=lambda coro: coro.close())
    monkeypatch.setattr("app.conversation.ModelGateway", gateway)
    for name, value in {"store":store, "runtime":runtime, "schedule":schedule, "AUTH_USER":None, "AUTH_PASSWORD":None}.items():
        monkeypatch.setattr(main, name, value)

    def create(status="completed", **options):
        body = RunCreate(requirement="核验两次采集记录的图件关联", **options)
        rid = asyncio.run(runtime.create(scene["id"], body))
        store.update_run(rid, status=status)
        return rid

    return SimpleNamespace(store=store, runtime=runtime, client=TestClient(main.app), create=create,
                           main=main, complete=complete, profiles=profiles, schedule=schedule)


def url(rid):
    return f"/api/agent/runs/{rid}/conversation"


ASK = {"mode":"ask", "message":"下一步怎么做？", "request_id":"ask-1"}
ITERATE = {"mode":"iterate", "message":"按建议补充来源核对", "request_id":"iterate-1"}


@pytest.mark.parametrize("status", ["paused", "failed", "stopped", "cancelled", "completed"])
def test_question_and_iteration_are_persistent_and_idempotent(workbench, status):
    w = workbench
    rid = w.create(status)
    before = w.store.get_run(rid)
    w.store.artifact(rid, "design", {"design":"图件追溯", "secret":"private-field"}, "architect", ["public"])
    w.store.artifact(rid, "metrics", {"verified_result":"private-metric"}, "metrics", ["internal"])
    w.store.event(rid, "model_request", "product", {"body":"private-trace"})
    turn = w.client.post(url(rid), json=ASK).json()
    assert turn["source"] == "model" and "核对来源" in turn["answer"]
    w.profiles.resolve.assert_called_once_with("bound", 2)
    prompt = w.complete.await_args.args[1]
    assert "图件追溯" in prompt and "private-" not in prompt and "hidden" not in prompt
    assert w.client.post(url(rid), json=ASK).json() == turn
    assert w.client.post(url(rid), json={**ASK, "message":"新问题"}).status_code == 409
    w.complete.assert_awaited_once()
    w.schedule.assert_not_called()
    after = w.store.get_run(rid)
    assert before["status"] == after["status"] == status and before["updated_at"] == after["updated_at"]
    assert after["last_message_at"] == turn["created_at"]
    fork = w.client.post(url(rid), json=ITERATE).json()
    assert fork["source"] == "iteration"
    assert w.client.post(url(rid), json=ITERATE).json() == fork
    w.schedule.assert_called_once()
    child = w.store.get_run(fork["child_run_id"])
    assert child["parent_run_id"] == rid and child["iteration"] == ITERATE["message"]
    assert child["status"] == "queued" and w.store.run_status(rid) == status
    assert child["requirement"].endswith(ITERATE["message"]) and before["requirement"] in child["requirement"]
    for key in ("team_snapshot", "model_profile", "scene_revision", "function_inputs", "decision_mode"):
        assert child[key] == before[key]
    assert w.client.get(url(rid)).json()["turns"] == [turn, fork] == Store(w.store.path).conversation(rid)
    assert w.client.get(url(child["id"])).json()["turns"] == []
    rows = {r["id"]:r for r in w.client.get("/api/agent/runs").json()}
    assert rows[rid]["last_message_at"] == fork["created_at"] and rows[child["id"]]["iteration"] == ITERATE["message"]


def test_follow_up_sees_ancestors_but_not_future_edits(workbench):
    w = workbench
    rid = w.create()
    w.store.artifact(rid, "implementation", {"source_files":{"src/app.js":"priorCode()"}}, "developer", ["public"])
    w.client.post(url(rid), json=ASK).raise_for_status()
    w.client.post(url(rid), json={**ASK, "request_id":"ask-2", "message":"怎么核验？"}).raise_for_status()
    assert ASK["message"] in w.complete.await_args.args[1]
    child = w.client.post(url(rid), json=ITERATE).json()["child_run_id"]
    w.store.update_run(child, status="failed")
    w.store.artifact(rid, "implementation", {"source_files":{"src/app.js":"laterCode()"}}, "developer", ["public"])
    w.client.post(url(rid), json={**ASK, "request_id":"other", "message":"不能出现在子轮次"}).raise_for_status()
    w.client.post(url(child), json={**ASK, "message":"之前怎么说的？"}).raise_for_status()
    prompt = w.complete.await_args.args[1]
    assert "怎么核验？" in prompt and "核对来源" in prompt and ITERATE["message"] in prompt
    assert "不能出现在子轮次" not in prompt and "priorCode" not in prompt
    grandchild = w.client.post(url(child), json={**ITERATE, "message":"增加时间筛选"}).json()["child_run_id"]
    config = w.store.record("run_config", grandchild)
    requirement = w.store.get_run(grandchild)["requirement"]
    assert "增加时间筛选" in requirement and ITERATE["message"] in requirement
    model = SimpleNamespace(complete=AsyncMock(return_value="newCode()"))
    asyncio.run(w.runtime.write_js(config, "service-recovery", {"instructions":"开发"},
                {"requirement":requirement, "design":{}}, {"objects":[{"id":"1","type":"record"}]},
                AsyncMock(return_value={}), model=model))
    assert "priorCode" in model.complete.await_args.args[1] and "laterCode" not in model.complete.await_args.args[1]


def test_preview_and_model_failure_use_records_without_leaking_errors(workbench):
    w = workbench
    rid = w.create("failed", preview_prompts=True)
    w.store.save_task_state(rid, "quality", status="failed", error="验收失败，预览未完成")
    reply = w.client.post(url(rid), json=ASK).json()
    assert reply["source"] == "record" and "验收失败" in reply["answer"]
    w.profiles.resolve.assert_not_called()
    child = w.client.post(url(rid), json=ITERATE).json()["child_run_id"]
    assert w.store.record("run_config", child)["preview_prompts"]
    w.complete.side_effect = RuntimeError("secret")
    offline = w.client.post(url(w.create()), json=ASK).json()
    assert offline["source"] == "record" and "secret" not in offline["answer"]


def test_validation_auth_and_legacy(workbench, monkeypatch):
    w = workbench
    assert w.client.post(url("missing"), json=ASK).status_code == 404
    rid = w.create("running")
    assert w.client.post(url(rid), json=ASK).status_code == 409
    assert w.client.post(url(rid), json=ITERATE).status_code == 409
    for invalid in ({"message":" "}, {"message":"x"*4001}, {"mode":"redo"}, {"scene_id":"other"}):
        assert w.client.post(url(rid), json={**ASK, **invalid}).status_code == 422
    old = w.store.create_run("legacy", "历史任务", "rule")
    w.store.update_run(old, status="completed")
    assert w.client.post(url(old), json=ASK).json()["source"] == "record"
    assert w.client.post(url(old), json=ITERATE).status_code == 409
    monkeypatch.setattr(w.main, "AUTH_USER", "demo")
    monkeypatch.setattr(w.main, "AUTH_PASSWORD", "demo")
    assert w.client.get(url(old)).status_code == w.client.post(url(old), json=ASK).status_code == 401


def test_simultaneous_requests_and_status_races_do_not_fork(workbench):
    w = workbench
    rid = w.create("paused")
    original = w.runtime.get_snapshot.return_value

    async def race():
        entered, release = asyncio.Event(), asyncio.Event()

        async def wait(*args, **kwargs):
            entered.set()
            await release.wait()
            return original

        w.runtime.get_snapshot.side_effect = wait
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=w.main.app), base_url="http://test") as client:
            pending = asyncio.create_task(client.post(url(rid), json=ITERATE))
            await asyncio.wait_for(entered.wait(), timeout=5)
            assert (await client.post(url(rid), json=ITERATE)).status_code == 409
            w.store.update_run(rid, status="running")
            release.set()
            assert (await pending).status_code == 409

    asyncio.run(race())
    assert len(w.store.list_runs()) == 1 and not w.store.conversation(rid)
    assert not w.runtime.pending_conversations
    w.schedule.assert_not_called()
