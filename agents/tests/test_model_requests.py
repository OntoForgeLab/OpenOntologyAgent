import asyncio
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from threading import Thread
from unittest.mock import AsyncMock

from openai import APIStatusError
import pytest

from app import settings
from app.delivery_contract import Registry
from app.delivery_runtime import DeliveryRuntime
from app.model_gateway import ModelGateway
from app.prompt_trace import PromptRecorder
from app.model_profiles import ModelInput, ModelProfiles, ModelUpdate
from app.schemas import RunCreate
from app.store import Store


@contextmanager
def chat_endpoint(redirect=None, content="const generated = true;"):
    received = []

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_POST(self):
            data = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            received.append((self.path, self.headers, data))
            if redirect:
                self.send_response(307)
                self.send_header("Location", redirect)
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
            reply = {"id":"local", "object":"chat.completion", "created":0, "model":data["model"],
                     "choices":[{"index":0, "finish_reason":"stop",
                                 "message":{"role":"assistant", "content":content}}]}
            body = json.dumps(reply).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            yield f"http://127.0.0.1:{server.server_port}", received
        finally:
            server.shutdown()
            thread.join(5)


def test_model_selection_pins_request_and_replay_across_edits_and_restart(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "RUNS", tmp_path / "runs")
    with chat_endpoint() as (origin, requests):
        monkeypatch.setattr(settings, "MODEL_BASE_URL", origin + "/original/v1")
        monkeypatch.setattr(settings, "MODEL_API_KEY", "original-test-key")
        monkeypatch.setattr(settings, "MODEL_NAME", "original-model")
        store = Store(tmp_path / "runs.db")
        agents = Registry(store)
        agents.seed()
        profiles = ModelProfiles(store)
        profiles.seed()
        tools = AsyncMock()
        tools.call.return_value = {"files":["src/app.js"]}
        runtime = DeliveryRuntime(store, agents, tools, model_profiles=profiles)
        scene = {"id":"service-recovery", "kind":"service-recovery", "name":"测试图件", "revision":"v1", "team_id":"team-service-recovery"}
        item = {"id":"figure-1", "type":"remote-figure", "name":"登记图件", "properties":{}}
        runtime.get_snapshot = AsyncMock(return_value={"scene":scene, "objects":[item], "links":[]})
        requirement = RunCreate(requirement="为已公开的图件生成筛选与核验视图")
        original = asyncio.run(runtime.create("service-recovery", requirement))
        other = ModelInput(name="第二个网关", model_name="other-model", base_url=origin + "/other/v1",
                           api_key="other-test-key", temperature=0.55, max_tokens=1234, timeout_seconds=17)
        saved = profiles.save(other)
        profiles.set_default(saved["id"])
        second = asyncio.run(runtime.create("service-recovery", requirement))
        update = ModelUpdate(**{**other.model_dump(), "version":1, "api_key":"revised-test-key", "temperature":0.7, "thinking_mode":"disabled"})
        profiles.save(update, saved["id"])
        third = asyncio.run(runtime.create("service-recovery", requirement))
        restarted = DeliveryRuntime(store, agents, tools, model_profiles=ModelProfiles(Store(tmp_path / "runs.db")))
        task = {"task_id":"implementation","output_schema":"CodeChange"}
        actor = {"id":"developer","instructions":"输出可执行脚本"}
        for run in (original, second, third, second):
            config = store.record("run_config", run)
            asyncio.run(restarted.perform(config, actor, task, run, {"requirement":"筛选记录", "design":{}}))
            replay = store.export_replay(run)
            manifest = next(a["content"] for a in replay["artifacts"] if a["artifact_id"] == "AgentManifest")
            assert manifest["model_profile"] == config["model_profile"]
            assert set(manifest["model_profile"]) == {"id","version","name","model_name"}
            assert all(token not in json.dumps(replay) for token in ("original-test-key","other-test-key","revised-test-key", origin))
        assert [path for path, _, _ in requests] == [
            "/original/v1/chat/completions", *["/other/v1/chat/completions"] * 3]
        assert [(headers["Authorization"], data["model"], data["temperature"], data["max_tokens"])
                for _,headers,data in requests] == [
            ("Bearer original-test-key","original-model",0.1,7000),
            ("Bearer other-test-key","other-model",0.55,1234),
            ("Bearer revised-test-key","other-model",0.7,1234),
            ("Bearer other-test-key","other-model",0.55,1234),
        ]
        assert requests[2][2]["chat_template_kwargs"] == {"enable_thinking":False}
        assert all("chat_template_kwargs" not in requests[i][2] for i in (0,1,3))
        with restarted.task_model({}) as legacy:
            asyncio.run(legacy.complete("system","legacy"))
        assert requests[-1][0] == "/original/v1/chat/completions"


def test_probe_uses_profile_only_and_rejects_redirects(monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "ambient-test-key")
    monkeypatch.setenv("OPENAI_CUSTOM_HEADERS", "X-Ambient: ambient-test-header\nAuthorization: Bearer ambient-test-key")
    with chat_endpoint() as (target, target_requests):
        profile = dict(base_url=target + "/v1", model_name="stub", api_key="", temperature=0.2,
                       max_tokens=512, timeout_seconds=4, thinking_mode="default")
        asyncio.run(ModelGateway.probe(profile))
        assert len(target_requests) == 1
        assert target_requests[0][1]["Authorization"] is None and target_requests[0][1]["X-Ambient"] is None
        assert target_requests[0][2]["model"] == "stub"
        with chat_endpoint(redirect=target + "/redirected") as (first, forwarded):
            with pytest.raises(APIStatusError):
                asyncio.run(ModelGateway.probe({**profile, "base_url":first, "api_key":"local-test-key"}))
            assert len(forwarded) == 1
        assert len(target_requests) == 1


def test_prompt_preview_matches_wire_and_replay(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "RUNS", tmp_path)
    store = Store(tmp_path / "preview.db")
    run_id = store.create_run("service-recovery", "核对影像日期", "rule")
    store.update_run(run_id, status="running")
    recorder = PromptRecorder(store)

    async def exercise(origin, requests):
        profile = dict(base_url=origin + "/v1", model_name="demo", api_key="private-test-token",
                       temperature=0.2, max_tokens=600, timeout_seconds=10, thinking_mode="disabled")
        config = {"scene_revision":"published-v1", "preview_prompts": True}
        with recorder.bind(run_id, config, {"task_id":"objects"}, {"id":"recovery-expert","version":3}, 1), ModelGateway(profile) as model:
            call = asyncio.create_task(model.complete("角色职责", "场景规则和需求", 200))
            try:
                for _ in range(100):
                    if pending := recorder.pending_ids(run_id):
                        break
                    await asyncio.sleep(.02)
                assert len(pending) == 1 and not requests
                with pytest.raises(ValueError):
                    recorder.approve("other-run", pending[0])
                recorder.approve(run_id, pending[0])
                assert await asyncio.wait_for(call, 10)
                with pytest.raises(ValueError):
                    recorder.approve(run_id, pending[0])
            finally:
                recorder.cancel(run_id)

    with chat_endpoint() as (origin, requests):
        asyncio.run(exercise(origin, requests))
    events = store.export_replay(run_id)["events"]
    preview, sent, result = [e["payload"] for e in events if e["type"] in {"model_request_preview","model_request","model_response"}]
    assert preview == sent
    assert sent["body"] == requests[0][2]
    assert sent["request_id"] == result["request_id"] and result["http_status"] == 200
    assert sent["agent_version"] == 3 and sent["scene_revision"] == "published-v1"
    assert "private-test-token" not in str(events)


def test_pausing_a_preview_releases_worker_without_dispatch(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "RUNS", tmp_path)
    store = Store(tmp_path / "pause.db")
    run_id = store.create_run("service-recovery", "核对", "rule")
    store.update_run(run_id, status="running")
    recorder = PromptRecorder(store)

    async def pause_preview(origin):
        profile = dict(base_url=origin + "/v1", model_name="demo", api_key="", temperature=0.1,
                       max_tokens=600, timeout_seconds=10, thinking_mode="default")
        with recorder.bind(run_id, {"preview_prompts": True}, {"task_id":"objects"}, {"id":"expert"}, 1), ModelGateway(profile) as model:
            call = asyncio.create_task(model.complete("角色职责", "需求"))
            try:
                for _ in range(100):
                    if recorder.pending_ids(run_id):
                        break
                    await asyncio.sleep(.02)
                assert recorder.pending_ids(run_id)
            finally:
                store.update_run(run_id, status="paused")
                recorder.cancel(run_id)
            with pytest.raises(RuntimeError):
                await asyncio.wait_for(call, 10)
            assert not recorder.pending_ids(run_id)

    with chat_endpoint() as (origin, requests):
        asyncio.run(pause_preview(origin))
    assert not requests
    assert [e["type"] for e in store.events(run_id)] == ["run_created", "model_request_preview"]


def test_discussion_hash_matches_wire_without_storing_response(tmp_path, monkeypatch):
    from hashlib import sha256
    monkeypatch.setattr(settings, "RUNS", tmp_path)
    store = Store(tmp_path / "trace.db")
    run = store.create_run("demo", "复核方案", "vote")
    recorder = PromptRecorder(store)
    raw = {"reason": "  不保存原始响应  ", "preferred": "metric_plan"}
    with chat_endpoint(content=json.dumps(raw)) as (origin, _):
        profile = dict(base_url=origin + "/v1", model_name="demo", api_key="", temperature=0.1,
                       max_tokens=600, timeout_seconds=10, thinking_mode="default")
        task = {"task_id": "source_vote", "output_schema": "OfferVote"}
        with recorder.bind(run, {}, task, {"id": "reviewer"}, 1), ModelGateway(profile) as model:
            assert asyncio.run(model.json("角色职责", "需求")) == raw
    event, = [e for e in store.events(run) if e["type"] == "model_response"]
    expected = '{"preferred":"metric_plan","reason":"不保存原始响应"}'
    assert event["payload"]["result_sha256"] == sha256(expected.encode()).hexdigest()
    assert "不保存原始响应" not in str(event)


def test_example_endpoint_never_sends_a_request(monkeypatch):
    for url in ("https://gateway.example.invalid/v1", "http://your-model-gateway/v1"):
        monkeypatch.setattr(settings, "MODEL_BASE_URL", url)
        with pytest.raises(ValueError, match="未配置模型网关"):
            ModelGateway()


def test_role_model_override_is_pinned_and_used_only_by_that_role(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "RUNS", tmp_path / "runs")
    with chat_endpoint() as (default_origin, default_requests), chat_endpoint() as (role_origin, role_requests):
        monkeypatch.setattr(settings, "MODEL_BASE_URL", default_origin + "/default/v1")
        monkeypatch.setattr(settings, "MODEL_NAME", "default-model")
        monkeypatch.setattr(settings, "MODEL_API_KEY", "")
        store = Store(tmp_path / "roles.db")
        agents = Registry(store)
        agents.seed()
        profiles = ModelProfiles(store)
        profiles.seed()
        selected = profiles.save(ModelInput(name="前端专用", base_url=role_origin + "/role/v1",
                                            model_name="role-model", thinking_mode="enabled"))
        runtime = DeliveryRuntime(store, agents, AsyncMock(), model_profiles=profiles)
        runtime.tools.call.return_value = {"files":["src/app.js"]}
        scene = {"id":"service-recovery", "kind":"service-recovery", "name":"角色模型", "revision":"v1"}
        item = {"id":"figure-1", "type":"remote-figure", "name":"登记图件", "properties":{}}
        runtime.get_snapshot = AsyncMock(return_value={"scene":scene, "objects":[item], "links":[]})
        body = RunCreate(requirement="为已公开的图件生成筛选与核验视图", role_models={"developer":selected["id"]})
        run_id = asyncio.run(runtime.create("service-recovery", body))
        config = store.record("run_config", run_id)
        assert config["model_profile"]["model_name"] == "default-model"
        assert config["role_model_profiles"]["developer"] == {
            "id":selected["id"], "version":1, "name":"前端专用", "model_name":"role-model"}
        actor = next(agent for agent in config["team_snapshot"]["agents"] if agent["id"] == "developer")
        task = {"task_id":"implementation", "output_schema":"CodeChange"}
        bound = runtime.task_config(config, actor)
        with runtime.prompt_recorder.bind(run_id, bound, task, actor, 1):
            asyncio.run(runtime.perform(bound, actor, task, run_id,
                                        {"requirement":"筛选记录", "design":{}}))
        assert not default_requests
        assert len(role_requests) == 1
        assert role_requests[0][0] == "/role/v1/chat/completions"
        assert role_requests[0][2]["chat_template_kwargs"] == {"enable_thinking":True}
        manifest = store.latest_artifact(run_id, "AgentManifest")["content"]
        assert manifest["role_model_profiles"] == config["role_model_profiles"]
        request = next(event for event in store.events(run_id) if event["type"] == "model_request")
        assert request["payload"]["model_profile"]["model_name"] == "role-model"
