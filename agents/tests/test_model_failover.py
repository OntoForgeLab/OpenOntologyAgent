import asyncio
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from threading import Thread
from unittest.mock import AsyncMock

import pytest

from app import settings
from app.delivery_contract import Registry
from app.delivery_runtime import DeliveryRuntime
from app.model_gateway import EmptyCompletion, ModelError
from app.model_profiles import CredentialError, ModelInput, ModelProfiles, RoutingSettings
from app.prompt_trace import PromptRecorder
from app.schemas import RunCreate
from app.store import Store


REFS = [
    {"id":"primary", "version":1, "name":"主模型", "model_name":"primary-model"},
    {"id":"backup", "version":2, "name":"第一备用", "model_name":"backup-model"},
    {"id":"last", "version":3, "name":"最后备用", "model_name":"last-model"},
]


class FakeProfiles:
    resolution_errors = {}

    def resolve(self, model_id, version):
        if model_id in self.resolution_errors:
            raise self.resolution_errors[model_id]
        return {"base_url":model_id, "version":version}


class FakeGateway:
    behaviors = {}
    calls = []

    def __init__(self, profile, *, exact_prompts):
        self.model_id = profile["base_url"]
        assert exact_prompts is True

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return None

    async def complete(self, system, user, max_tokens=6000):
        self.calls.append(self.model_id)
        behavior = self.behaviors[self.model_id]
        if isinstance(behavior, Exception):
            raise behavior
        return behavior

    async def json(self, system, user, max_tokens=5000):
        return {"text":await self.complete(system, user, max_tokens)}


@pytest.fixture(autouse=True)
def reset_fake_gateway():
    FakeGateway.behaviors = {}
    FakeGateway.calls = []
    FakeProfiles.resolution_errors = {}
    yield


def failing_runtime(tmp_path, monkeypatch, *, fallbacks=True):
    monkeypatch.setattr("app.model_failover.ModelGateway", FakeGateway)
    monkeypatch.setattr("app.delivery_runtime.ModelGateway", FakeGateway)
    store = Store(tmp_path / "failover.db")
    run_id = store.create_run("demo", "验证降级", "rule")
    runtime = DeliveryRuntime(store, None, None, model_profiles=FakeProfiles())
    config = {"model_profile":REFS[0], "scene_revision":"v1", "_model_execution":{}}
    if fallbacks:
        config["model_fallbacks"] = REFS[1:]
    return runtime, store, run_id, config


def run_with_trace(runtime, store, run_id, config, call):
    task = {"task_id":"requirements", "output_schema":"RequirementSpec"}
    agent = {"id":"product", "version":1}
    with runtime.prompt_recorder.bind(run_id, config, task, agent, 1):
        return asyncio.run(call())


@pytest.mark.parametrize("error", [
    ModelError("模型服务返回 HTTP 500"),
    ModelError("模型服务响应超时，请检查网关连通性或调高超时时间"),
    EmptyCompletion("模型返回了空正文"),
    ModelError("模型输出达到 token 上限，未获得完整答复"),
    ModelError("模型未返回完整 JSON（363 字符），可能被输出上限截断"),
])
def test_model_errors_switch_once_and_keep_the_replacement(tmp_path, monkeypatch, error):
    runtime, store, run_id, config = failing_runtime(tmp_path, monkeypatch)
    FakeGateway.behaviors = {"primary":error, "backup":"ok", "last":"unused"}

    async def call():
        with runtime.task_model(config) as gateway:
            assert await gateway.complete("system", "first") == "ok"
            # A later call in this task must not return to the failed primary.
            assert await gateway.json("system", "second") == {"text":"ok"}

    run_with_trace(runtime, store, run_id, config, call)
    assert FakeGateway.calls == ["primary", "backup", "backup"]
    assert config["_model_execution"]["model_profile"] == REFS[1]
    events = store.events(run_id)
    fallback, = [event for event in events if event["type"] == "model_fallback"]
    assert fallback["payload"] == {
        "task_id":"requirements", "attempt":1, "from_model":REFS[0],
        "to_model":REFS[1], "reason":str(error),
    }


@pytest.mark.parametrize("error", [KeyError("missing"), CredentialError("凭据不可解析")])
def test_profile_resolution_errors_can_switch(tmp_path, monkeypatch, error):
    runtime, store, run_id, config = failing_runtime(tmp_path, monkeypatch)
    FakeProfiles.resolution_errors = {"primary":error}
    FakeGateway.behaviors = {"backup":"ok", "last":"unused"}

    async def call():
        with runtime.task_model(config) as gateway:
            assert await gateway.complete("system", "first") == "ok"
            assert await gateway.complete("system", "second") == "ok"

    run_with_trace(runtime, store, run_id, config, call)
    assert FakeGateway.calls == ["backup", "backup"]
    assert len([event for event in store.events(run_id) if event["type"] == "model_fallback"]) == 1


def test_all_profiles_failing_is_an_explicit_task_error(tmp_path, monkeypatch):
    runtime, store, run_id, config = failing_runtime(tmp_path, monkeypatch)
    FakeGateway.behaviors = {ref["id"]:ModelError(ref["id"] + " unavailable") for ref in REFS}

    async def call():
        with runtime.task_model(config) as gateway:
            with pytest.raises(ModelError, match="主模型及备用模型均不可用"):
                await gateway.complete("system", "request")

    run_with_trace(runtime, store, run_id, config, call)
    assert FakeGateway.calls == ["primary", "backup", "last"]
    assert config["_model_execution"]["model_profile"] == REFS[-1]
    assert len([event for event in store.events(run_id) if event["type"] == "model_fallback"]) == 2


def register_backups(profiles):
    return [profiles.save(ModelInput(name=f"Backup {i}", base_url=f"https://backup-{i}.example.invalid/v1",
                                     model_name="chat"))["id"] for i in range(3)]


def test_new_endpoints_are_opt_in_for_smart_routing(tmp_path):
    profiles = ModelProfiles(Store(tmp_path / "routes.db"))
    profiles.seed()
    register_backups(profiles)
    body = RunCreate(requirement="新增模型不自动接收任务")
    assert profiles.routing_refs(body, {"product", "developer"}) == {"role_model_policy": "smart-v1"}


def configure_smart_routing(profiles):
    backups = register_backups(profiles)
    default = profiles.default_ref()["id"]
    chains = {"product": [*backups, default], "architect": [*backups, default],
              "frontend": [*reversed(backups), default]}
    return profiles.save_routing(RoutingSettings(
        version=1, default_mode="smart", unified_model=None, chains=chains,
        default_backups=backups, custom={},
    ))


@pytest.mark.parametrize("working_index", range(4))
def test_one_available_model_serves_every_smart_role(tmp_path, monkeypatch, working_index):
    runtime, store, rid, _ = failing_runtime(tmp_path, monkeypatch)
    profiles = ModelProfiles(store)
    profiles.seed()
    routing = configure_smart_routing(profiles)
    working = [profiles.default_ref()["id"], *routing["default_backups"]][working_index]
    members = {"product", "frontend", "architect", "developer", "tester", "scene-expert"}
    plan = profiles.routing_refs(RunCreate(requirement="为演示准备调度台"), members)
    ids = {p["id"] for p in profiles.list()}
    FakeGateway.behaviors = {key:("ok" if key == working else ModelError("HTTP 503")) for key in ids}
    for role in members:
        cfg = runtime.task_config(plan, {"id":role})
        chain = [ref["id"] for ref in [cfg["model_profile"], *cfg["model_fallbacks"]]]
        assert len(chain) == len(ids) and set(chain) == ids
        FakeGateway.calls.clear()
        with runtime.task_model(cfg) as gateway:
            assert run_with_trace(runtime, store, rid, cfg, lambda:gateway.complete("system", "test")) == "ok"
        assert FakeGateway.calls == chain[:chain.index(working)+1]
        assert cfg["_model_execution"]["model_profile"]["id"] == working


def test_existing_profiles_and_routing_survive_startup(tmp_path):
    store = Store(tmp_path / "old.db")
    profiles = ModelProfiles(store)
    primary = "previous-model"
    store.seed_record("llm_profile", primary, {"id": primary, "name": "Original",
                      "base_url": "https://original.example.invalid/v1", "model_name": "original", "sealed_key": ""})
    store.seed_record("llm_default", "active", {"id": primary})
    backup = register_backups(profiles)[0]
    strategy = {"default_mode":"smart", "chains":{"developer":[primary, backup]},
                "unified_model":None, "custom":{}}
    store.seed_record("llm_routing", "active", strategy)
    before = profiles.list()
    profiles.seed()
    profiles.seed()
    assert profiles.routing() == {**strategy, "version": 1}
    assert profiles.list() == before
    assert profiles.default_ref()["id"] == primary
    refs = profiles.routing_refs(RunCreate(requirement="验证原有模型调度策略"), {"developer"})
    assert refs["role_model_fallbacks"]["developer"][0]["id"] == backup


@pytest.mark.parametrize("code", ["syntax:Illegal break statement", "app-view:navigation", "app-view:empty", "app-view:title"])
def test_repeated_quality_issue_rotates_then_can_return_to_only_healthy_model(tmp_path, monkeypatch, code):
    runtime, store, rid, _ = failing_runtime(tmp_path, monkeypatch)
    plan = [{"task_id":"implementation", "depends_on":[]}, {"task_id":"quality", "depends_on":["implementation"]}]
    def fail(n):
        store.save_task_state(rid,"implementation",status="completed",attempt=n,model_profile=REFS[0])
        store.artifact(rid,"BuildArtifact",{"ok":False,"repair_target":"implementation",
                                            "failure_code":code}, "tester", [])
        return runtime.schedule_repair(rid, plan)
    assert fail(1) == "implementation"
    first = runtime.repair_context(rid, "implementation", 2)
    assert not first["repeated"] and not first["standard_components"]
    assert fail(2) == "implementation"
    repair = runtime.repair_context(rid, "implementation", 3)
    assert repair["repeated"] and repair["standard_components"]
    cfg = {"model_profile":REFS[0], "model_fallbacks":REFS[1:]}
    runtime.select_repair_model(cfg,repair)
    FakeGateway.behaviors = {"backup": ModelError("HTTP 500"), "last": ModelError("timeout"), "primary":"ok"}
    with runtime.task_model(cfg) as gateway:
        assert run_with_trace(runtime,store,rid,cfg,lambda:gateway.complete("system","test")) == "ok"
    assert FakeGateway.calls == ["backup","last","primary"]
    switches = [e["payload"] for e in store.events(rid) if e["type"] == "model_fallback"]
    assert [e["to_model"]["id"] for e in switches] == FakeGateway.calls
    assert fail(3) is None


def test_business_validation_failure_does_not_switch_models(tmp_path, monkeypatch):
    runtime, store, run_id, config = failing_runtime(tmp_path, monkeypatch)
    FakeGateway.behaviors = {"primary":ValueError("验收失败，业务约束不满足"), "backup":"must-not-run"}

    async def call():
        with runtime.task_model(config) as gateway:
            with pytest.raises(ValueError, match="验收失败"):
                await gateway.complete("system", "request")

    run_with_trace(runtime, store, run_id, config, call)
    assert FakeGateway.calls == ["primary"]
    assert not [event for event in store.events(run_id) if event["type"] == "model_fallback"]


def test_explicit_role_binding_does_not_switch(tmp_path, monkeypatch):
    runtime, store, run_id, config = failing_runtime(tmp_path, monkeypatch, fallbacks=False)
    FakeGateway.behaviors = {"primary":ModelError("HTTP 500"), "backup":"must-not-run"}

    async def call():
        with runtime.task_model(config) as gateway:
            with pytest.raises(ModelError, match="HTTP 500"):
                await gateway.complete("system", "request")

    run_with_trace(runtime, store, run_id, config, call)
    assert FakeGateway.calls == ["primary"]
    assert not [event for event in store.events(run_id) if event["type"] == "model_fallback"]


@contextmanager
def status_endpoint(status, content="ok"):
    received = []

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_POST(self):
            data = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            received.append(data)
            if status == 200:
                reply = {"id":"local", "object":"chat.completion", "created":0, "model":data["model"],
                         "choices":[{"index":0, "finish_reason":"stop",
                                     "message":{"role":"assistant", "content":content}}]}
            else:
                reply = {"error":{"message":"private-upstream-body-must-not-leak"}}
            body = json.dumps(reply).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            yield f"http://127.0.0.1:{server.server_port}/v1", received
        finally:
            server.shutdown()
            thread.join(5)


def test_http_500_switches_and_wire_trace_uses_the_actual_profile(tmp_path):
    store = Store(tmp_path / "http-failover.db")
    profiles = ModelProfiles(store)
    profiles.seed()
    with status_endpoint(500) as (primary_url, primary_requests), status_endpoint(200) as (backup_url, backup_requests):
        primary = profiles.save(ModelInput(name="故障主模型", base_url=primary_url, model_name="primary-wire"))
        backup = profiles.save(ModelInput(name="正常备用", base_url=backup_url, model_name="backup-wire"))
        primary_ref = profiles.ref(primary["id"])
        backup_ref = profiles.ref(backup["id"])
        runtime = DeliveryRuntime(store, None, None, model_profiles=profiles)
        run_id = store.create_run("demo", "验证 HTTP 降级", "rule")
        config = {"model_profile":primary_ref, "model_fallbacks":[backup_ref],
                  "scene_revision":"v1", "_model_execution":{}}
        task = {"task_id":"requirements", "output_schema":"RequirementSpec"}
        agent = {"id":"product", "version":1}

        async def call():
            with runtime.task_model(config) as gateway:
                assert await gateway.complete("system", "first") == "ok"
                assert await gateway.complete("system", "second") == "ok"

        with runtime.prompt_recorder.bind(run_id, config, task, agent, 1):
            asyncio.run(call())

    # ModelGateway performs its own single transport retry before task failover.
    assert len(primary_requests) == 2 and len(backup_requests) == 2
    requests = [event["payload"] for event in store.events(run_id) if event["type"] == "model_request"]
    assert [payload["model_profile"]["id"] for payload in requests] == [
        primary["id"], primary["id"], backup["id"], backup["id"]]
    fallback, = [event["payload"] for event in store.events(run_id) if event["type"] == "model_fallback"]
    assert fallback["from_model"] == primary_ref and fallback["to_model"] == backup_ref
    assert fallback["reason"] == "模型服务返回 HTTP 500"
    assert config["_model_execution"]["model_profile"] == backup_ref
    assert "private-upstream-body" not in json.dumps(store.export_replay(run_id), ensure_ascii=False)


def test_worker_persists_the_actual_replacement_in_task_state(tmp_path):
    store = Store(tmp_path / "worker-failover.db")
    profiles = ModelProfiles(store)
    profiles.seed()
    breakdown = json.dumps({"tasks":["筛选记录"], "acceptance":["记录可筛选"],
                            "source_first":True, "review":True, "reason":"先核验来源"}, ensure_ascii=False)
    with status_endpoint(500) as (primary_url, _), status_endpoint(200, breakdown) as (backup_url, _):
        primary = profiles.save(ModelInput(name="故障主模型", base_url=primary_url, model_name="primary-wire"))
        backup = profiles.save(ModelInput(name="正常备用", base_url=backup_url, model_name="backup-wire"))
        primary_ref, backup_ref = profiles.ref(primary["id"]), profiles.ref(backup["id"])
        agent = {"id":"product", "version":1, "instructions":"拆解需求", "prompt_templates":{}}
        config = {"scene_kind":"service-recovery", "scene_name":"降级演练", "scene_revision":"v1",
                  "adaptive":True, "delivery":{}, "business_rules":"",
                  "team_snapshot":{"agents":[agent]}, "role_model_profiles":{"product":primary_ref},
                  "role_model_fallbacks":{"product":[backup_ref]}}
        run_id = store.create_run("demo", "生成记录筛选应用", "rule", config)
        runtime = DeliveryRuntime(store, None, AsyncMock(), model_profiles=profiles)
        task = {"task_id":"requirements", "agent_id":"product", "input_refs":["requirement"],
                "output_schema":"RequirementSpec"}
        asyncio.run(runtime.worker(run_id, task, 1, "message-1"))

    state = store.task_state(run_id, "requirements")
    assert state["status"] == "completed" and state["model_profile"] == backup_ref
    completed = next(event["payload"] for event in store.events(run_id) if event["type"] == "task_completed")
    assert completed["model_profile"] == backup_ref
    requests = [event["payload"] for event in store.events(run_id) if event["type"] == "model_request"]
    assert requests[-1]["model_profile"] == backup_ref


def test_smart_defaults_and_derived_runs_pin_the_same_chains(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "RUNS", tmp_path / "runs")
    store = Store(tmp_path / "defaults.db")
    registry = Registry(store)
    registry.seed()
    profiles = ModelProfiles(store)
    profiles.seed()
    policy = configure_smart_routing(profiles)
    runtime = DeliveryRuntime(store, registry, AsyncMock(), model_profiles=profiles)
    scene = {"id":"service-recovery", "kind":"service-recovery", "name":"智能调度", "revision":"v1"}
    item = {"id":"figure-1", "type":"remote-figure", "name":"登记图件", "properties":{}}
    runtime.get_snapshot = AsyncMock(return_value={"scene":scene, "objects":[item], "links":[]})
    body = RunCreate(requirement="生成演示业务应用")
    run_id = asyncio.run(runtime.create("service-recovery", body))
    config = store.record("run_config", run_id)

    assert set(config["role_model_profiles"]) == {a["id"] for a in config["team_snapshot"]["agents"]}
    assert config["role_model_policy"] == "smart-v2"
    for role, chain in policy["chains"].items():
        refs = [config["role_model_profiles"][role], *config["role_model_fallbacks"][role]]
        assert [ref["id"] for ref in refs] == list(chain)
    for role in config["role_model_profiles"].keys() - policy["chains"].keys():
        assert config["role_model_profiles"][role] == profiles.default_ref()
        assert [ref["id"] for ref in config["role_model_fallbacks"][role]] == policy["default_backups"]
    exposed = store.get_run(run_id)
    assert exposed["role_model_fallbacks"] == config["role_model_fallbacks"]
    manifest = store.latest_artifact(run_id, "AgentManifest")["content"]
    assert manifest["role_model_fallbacks"] == config["role_model_fallbacks"]
    assert manifest["role_model_policy"] == "smart-v2"

    parent = {"id":run_id, "config":config, "rationale":"继承模型编排重算",
              "approval":None, "operator":"local-user"}
    child = asyncio.run(runtime.create("service-recovery", body, parent=parent))
    child_config = store.record("run_config", child)
    assert child_config["role_model_profiles"] == config["role_model_profiles"]
    assert child_config["role_model_fallbacks"] == config["role_model_fallbacks"]
    assert child_config["role_model_policy"] == "smart-v2"

    manual = asyncio.run(runtime.create("service-recovery", RunCreate(
        requirement="显式固定产品模型", role_models={"product":policy["default_backups"][-1]})))
    manual_config = store.record("run_config", manual)
    assert set(manual_config["role_model_profiles"]) == {"product"}
    assert "role_model_fallbacks" not in manual_config
    assert "role_model_policy" not in manual_config


def test_unified_custom_and_smart_strategies_are_isolated(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "RUNS", tmp_path / "runs")
    store = Store(tmp_path / "strategy.db")
    registry = Registry(store)
    registry.seed()
    profiles = ModelProfiles(store)
    profiles.seed()
    runtime = DeliveryRuntime(store, registry, AsyncMock(), model_profiles=profiles)
    scene = {"id":"service-recovery", "kind":"service-recovery", "name":"策略核对", "revision":"v1"}
    runtime.get_snapshot = AsyncMock(return_value={"scene":scene, "objects":[], "links":[]})
    first, second, third = register_backups(profiles)
    profiles.save_routing(RoutingSettings(version=1, default_mode="unified", unified_model=second,
        custom={"product":third,"other-team":"default"}, chains={"tester":["default",first]}))

    def create(parent=None, **kwargs):
        body = RunCreate(requirement="校验任务角色与模型配置", **kwargs)
        rid = asyncio.run(runtime.create(scene["id"], body, parent=parent))
        return rid, store.record("run_config", rid)

    rid, unified = create()
    assert unified["model_profile"]["id"] == second
    assert "role_model_profiles" not in unified and "role_model_fallbacks" not in unified
    assert unified["role_model_policy"] == "unified-v2"
    _, alternate = create(model_strategy="unified", unified_model="default")
    assert alternate["model_profile"]["id"] == "default"
    _, custom = create(model_strategy="custom")
    assert set(custom["role_model_profiles"]) == {"product"}
    assert custom["role_model_profiles"]["product"]["id"] == third
    assert "role_model_fallbacks" not in custom
    _, cleared = create(model_strategy="custom", role_models={})
    assert "role_model_profiles" not in cleared and cleared["model_profile"]["id"] == "default"
    _, smart = create(model_strategy="smart", strategy_version=2)
    assert smart["role_model_profiles"]["tester"]["id"] == "default"
    assert smart["role_model_fallbacks"]["tester"][0]["id"] == first
    with pytest.raises(ValueError, match="团队外"):
        create(model_strategy="custom", role_models={"unknown":"default"})
    with pytest.raises(ValueError, match="已更新"):
        create(model_strategy="smart", strategy_version=1)
    with pytest.raises(ValueError, match="自定义"):
        create(model_strategy="smart", role_models={"product":"default"})
    profiles.save_routing(RoutingSettings(**{**profiles.routing(), "default_mode":"smart"}))
    _, child = create(parent={"id":rid, "config":unified, "rationale":"保留原统一模型",
                              "approval":None, "operator":"local-user"})
    assert child["model_profile"] == unified["model_profile"]
    assert child["role_model_policy"] == "unified-v2" and "role_model_profiles" not in child
