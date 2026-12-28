"""The same acceptance gate protects single, negotiated and amended runs."""
import asyncio
import hashlib
import json
import runpy
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from fastapi.testclient import TestClient

from app import settings
from app.delivery_contract import Registry
from app.delivery_runtime import DeliveryRuntime
from app.discussion import PROPOSALS, discuss
from app.ontology_functions import FunctionUnavailable, checked_contract, validation_binding, verified_delivery
from app.schemas import AdjustmentPreview, DecisionInput, Recalculation, RunCreate
from app.store import Store

A = {"h1":"s2", "h2":"s2", "h4":"s3", "h5":"s3"}
B = {"h1":"s2", "h2":"s2", "h4":"s3", "h7":"s3"}
BASE = {"objective":"按需分配", "title":"可行方案", "risk":"可能等待", "rationale":"比较不同安排"}
call = asyncio.run


@pytest.fixture
def setup(monkeypatch, tmp_path):
    store = Store(tmp_path / "test.db")
    registry = Registry(store)
    registry.seed()
    runtime = DeliveryRuntime(store, registry, None)
    package = json.loads((settings.ROOT/"data/scene-packages/flood-shelter.json").read_text())
    scene = package["scene"]
    scene["revision"] = "revision-1"
    runtime.get_snapshot = AsyncMock(return_value=package)
    allocation = runpy.run_path(str(settings.ROOT/"ontology/functions/allocation.py"))["allocation"]

    async def invoke(config, operation, proposal=None, **kwargs):
        try:
            result = allocation(package, {**config["function_inputs"], "operation":operation, "proposal":proposal})
        except ValueError as exc:
            result = {"violation":str(exc)}
        return {**result, "function":config["validation"]["function"]}

    monkeypatch.setattr("app.delivery_runtime.invoke", invoke)

    def create(**overrides):
        params = {"requirement":"根据实际约束提出可行的调配建议", "function_inputs":{"closed_site_ids":["s1"]}, **overrides}
        return call(runtime.create(scene["id"], RunCreate(**params)))

    return SimpleNamespace(runtime=runtime, store=store, create=create, scene=scene, invoke=invoke)


@pytest.mark.parametrize("discussing", [False, True])
def test_gate_survives_routing(setup, discussing):
    rid = setup.create(discuss=discussing)
    config = setup.store.record("run_config", rid)
    assert config["shortage"]["gap"] == 2
    assert config["validation"]["function"]["code"] == "allocation"
    setup.store.artifact(rid, "requirements", {"routing":{"source_first":False, "review":True}}, "product", ["public"])
    run = setup.store.get_run(rid)
    new = setup.runtime.refine_plan(run, config, {"requirements":{"status":"completed"}})
    for tasks in (run["plan"]["tasks"], new):
        ids = {task["task_id"] for task in tasks}
        assert "domain_plan" in ids and not {"priority","small"} & ids
        assert ("mediation" in ids) is discussing and ("metric_plan" in ids) is discussing


def test_pinned_dependencies_and_recommended_team(setup):
    binding = setup.scene["delivery"]["validation"]
    assert validation_binding({"discussion":binding}) == binding
    with pytest.raises(ValueError, match="不一致"):
        validation_binding({"validation":binding,"discussion":{"function":{"code":"other","revision":"old"}}})
    with pytest.raises(ValueError, match="缺少"):
        validation_binding({"validation":{}})
    with pytest.raises(ValueError, match="快照字段"):
        checked_contract({"result":{"instructions":"test","facts":{},"snapshot_key":"objects"}})
    run = setup.store.get_run(setup.create(team_source="recommended"))
    assert run["team_source"] == "recommended" and run["team_snapshot"]["name"] == "SA 推荐团队"
    with pytest.raises(ValueError, match="同时指定"):
        setup.create(team_source="recommended", team_id="team-work")


def awaiting(setup):
    rid = setup.create(discuss=True)
    for task in setup.store.get_run(rid)["plan"]["tasks"]:
        setup.store.save_task_state(rid, task["task_id"], attempt=1, status="completed")
    options = [{**BASE,"assignments":values,"id":name} for name,values in zip(PROPOSALS,[A,B])]
    cid = setup.store.conflict(rid,"两案有分歧",options)
    setup.store.update_run(rid,status="waiting_decision")
    return setup.store.get_run(rid),cid


def test_reject_is_atomic_and_retains_feedback(setup):
    run,cid = awaiting(setup)
    body = DecisionInput(option_id="__reject__", rationale="请补充依据")
    call(setup.runtime.resolve(run,cid,body))
    with pytest.raises(ValueError):
        call(setup.runtime.resolve(run,cid,body))
    rid = run["id"]
    states = {s["task_id"]:s["status"] for s in setup.store.task_states(rid)}
    assert {k for k,v in states.items() if v=="invalidated"} == {*PROPOSALS,"mediation","design","shell","implementation","quality"}
    assert setup.store.revision_request(rid) == "请补充依据"
    assert setup.store.conflicts(rid)[0]["status"] == "superseded"
    assert setup.store.metrics(rid)["human_interventions"] == 1


def test_adjustment_preview_is_read_only_and_invalidated_after_decision(setup):
    run, cid = awaiting(setup)
    rid = run["id"]
    original = setup.store.conflicts(rid)
    events = setup.store.events(rid)
    preview = AdjustmentPreview(option_id="domain_plan", assignments=B)
    output = call(setup.runtime.check_adjustment(run, cid, preview))
    assert output["assignments"] == B and output["served"] == 15
    with pytest.raises(ValueError, match="无法入住"):
        call(setup.runtime.check_adjustment(run, cid, AdjustmentPreview(option_id="domain_plan", assignments={"h1": "s1"})))
    assert setup.store.conflicts(rid) == original
    assert setup.store.events(rid) == events
    assert setup.store.get_run(rid)["status"] == "waiting_decision"
    call(setup.runtime.resolve(run, cid, DecisionInput(option_id="metric_plan", rationale="选用已核验方案")))
    with pytest.raises(ValueError, match="失效"):
        call(setup.runtime.check_adjustment(run, cid, preview))


def test_manual_changes_cannot_override_constraints_or_reuse_a_decision(setup):
    run,cid = awaiting(setup)
    rid = run["id"]
    def change(mapping):
        body = DecisionInput(option_id="domain_plan", rationale="按现场情况调整", assignments=mapping)
        call(setup.runtime.resolve(run,cid,body))
    with pytest.raises(ValueError, match="无法入住"):
        change({"h1":"s1"})
    assert setup.store.get_run(rid)["status"] == "waiting_decision"
    change(B)
    with pytest.raises(ValueError):
        change(A)
    option = setup.runtime.chosen_offer(rid,"manual_plan")
    assert option["served"] == 15 and option["assignments"] == B
    assert setup.store.conflicts(rid)[0]["decision"]["based_on"] == "domain_plan"
    assert setup.store.events(rid)[-1]["payload"]["amended"] == option


def test_delegated_revision_is_identified_in_proposal_and_audit(setup):
    run,cid = awaiting(setup)
    body = DecisionInput(option_id="domain_plan", rationale="按授权调整方案", assignments=B,operator="delegated")
    call(setup.runtime.resolve(run,cid,body))
    option = setup.runtime.chosen_offer(run["id"],"manual_plan")
    assert option["producer"]=="delegated" and option["proposer"]=="受托修订"
    assert "受托" in option["title"] and "人工" not in option["rationale"]
    assert setup.store.events(run["id"])[-1]["payload"]["amended"] == option


def test_conflict_http_preview_rechecks_final_submission_and_preserves_history(setup, monkeypatch):
    from app import main
    run, cid = awaiting(setup)
    rid = run["id"]
    base = f"/api/agent/runs/{rid}"
    dialog = f"{base}/conflicts/{cid}"
    monkeypatch.setattr(main, "store", setup.store)
    monkeypatch.setattr(main, "runtime", setup.runtime)
    monkeypatch.setattr(main, "AUTH_USER", "operator")
    monkeypatch.setattr(main, "AUTH_PASSWORD", "session")
    setup.runtime.start = AsyncMock()
    client = TestClient(main.app)
    client.auth = ("operator", "session")
    original = setup.store.events(rid)
    change = {"option_id":"domain_plan", "assignments":B}
    invalid = {**change, "assignments":{"h1":"s1"}}
    assert client.post(dialog+"/preview", json=invalid).status_code == 422
    preview = client.post(dialog+"/preview", json=change)
    assert preview.status_code == 200 and preview.json()["served"] == 15
    assert set(preview.json()) <= {"served","verified","summary","waiting"}
    assert setup.store.events(rid) == original
    reason = {"operator":"delegated", "rationale":"按授权确认演练名单"}
    assert client.post(dialog+"/decide", json={**invalid, **reason}).status_code == 422
    assert setup.store.run_status(rid) == "waiting_decision" and not setup.runtime.start.called
    assert client.post(dialog+"/decide", json={**change, **reason}).is_success
    assert client.post(dialog+"/preview", json=change).status_code == 409
    assert client.post(dialog+"/decide", json={**change, **reason}).status_code == 409
    assert setup.runtime.start.call_count == 1
    setup.store.update_run(rid, status="completed")
    replay = client.get(base+"/replay").json()
    assert replay["conflicts"][0]["decision"]["operator"] == "delegated"
    assert replay["run"]["metrics"]["human_interventions"] == 0
    recalc = client.post(base+"/recalculate", json={"function_inputs":{"closed_site_ids":["s3"]}, **reason})
    assert recalc.status_code == 200 and recalc.json()["id"] != rid
    assert recalc.json()["parent_run_id"] == rid
    assert client.get(base+"/replay").json()["events"] == replay["events"]


def test_recalculation_preserves_source_and_prior_approval(setup):
    run,cid = awaiting(setup)
    call(setup.runtime.resolve(run,cid,DecisionInput(option_id="domain_plan",rationale="优先顺位")))
    rid = run["id"]
    setup.store.update_run(rid, status="completed")
    before = setup.store.export_replay(rid)
    new = call(setup.runtime.recalculate(rid,Recalculation(function_inputs={"closed_site_ids":["s3"]},rationale="增加停用点")))
    cfg = setup.store.record("run_config",new)
    assert cfg["parent_run_id"] == rid and cfg["previous_approval"]["assignments"] == A
    assert cfg["team_snapshot"] == run["team_snapshot"]
    assert cfg["function_inputs"]["closed_site_ids"] == ["s1","s3"]
    assert setup.store.events(rid) == before["events"]
    setup.store.update_run(new, status="completed")
    third = call(setup.runtime.recalculate(new,Recalculation(rationale="继续重算",operator="automated-test")))
    assert setup.store.record("run_config",third)["previous_approval"]["assignments"] == A
    assert setup.store.metrics(third)["human_interventions"] == 0


def test_resume_checks_version_and_late_worker(setup, monkeypatch):
    rid = setup.create()
    runtime = setup.runtime
    task = setup.store.get_run(rid)["plan"]["tasks"][0]
    setup.store.update_run(rid, status="failed")
    runtime.worker = AsyncMock()
    pending = runtime.tracked_worker(rid, task, 1, "message")
    with pytest.raises(ValueError, match="在途"):
        runtime.redo(rid, task["task_id"])
    call(pending)
    assert not runtime.busy(rid)
    setup.store.artifact(rid, "AgentManifest", {"runtime_sha256":"one"}, "platform", ["public"])
    monkeypatch.setenv("WORKBENCH_RUNTIME_SHA256","different")
    with pytest.raises(ValueError, match="运行版本"):
        runtime.check_resume(rid)
    monkeypatch.setenv("WORKBENCH_RUNTIME_SHA256","one")
    runtime.check_resume(rid)
    setup.store.save_record("run_config",rid,{"discussion_version":3, "function_contract":{"mapping":True}})
    with pytest.raises(ValueError, match="旧任务"):
        runtime.check_resume(rid)



def test_final_check_uses_display_version_content_and_bytes(setup, monkeypatch):
    rid = setup.create()
    config = setup.store.record("run_config",rid)
    root = settings.RUNS/rid/"workspace"
    snapshot_path = root/"data/snapshot.json"
    snapshot = json.loads(snapshot_path.read_text())
    offer = dict(BASE,assignments=A,id="domain_plan")
    offer.update(call(setup.invoke(config,"validate",offer))["result"])
    setup.store.artifact(rid,"domain_plan",offer,"expert",["public"])
    setup.store.artifact(rid,"design",{"decision":{"option_id":"domain_plan"}},"architect",["public"])
    snapshot.update(verified_delivery=verified_delivery(config,offer), shelter_decision={**config["shortage"], **offer})
    snapshot_path.write_text(json.dumps(snapshot))
    (root/"dist").mkdir()
    (root/"dist/index.html").write_bytes(b"demo")
    def verify(assignments=A):
        return call(setup.runtime.verify_delivery(rid, config, {"observed":{"assignments":assignments}},
                                                   {"sha256":hashlib.sha256(b"demo").hexdigest()}))
    assert verify()["option_id"] == "domain_plan"
    with pytest.raises(ValueError,match="实际显示"):
        verify(B)
    snapshot["shelter_decision"]["served"] = 99
    snapshot_path.write_text(json.dumps(snapshot))
    with pytest.raises(ValueError,match="选定方案"):
        verify()
    snapshot["shelter_decision"]["served"] = 14
    snapshot_path.write_text(json.dumps(snapshot))
    (root/"dist/index.html").write_bytes(b"altered")
    with pytest.raises(ValueError,match="已构建版本"):
        verify()
    monkeypatch.setattr("app.delivery_runtime.invoke",AsyncMock(side_effect=FunctionUnavailable("timeout")))
    with pytest.raises(FunctionUnavailable):
        verify()


def test_non_shelter_mapping_has_no_household_dependency():
    gateway = SimpleNamespace(json=AsyncMock(return_value={**BASE,"assignments":{"copy1":"west"}}))
    cfg = {"discussion":None,"discussion_version":4,"business_rules":"可用书籍","delivery":{},
           "function_contract":{"mapping":True,"instructions":"按册分配","facts":{"copies":{}}}}
    inputs = {"requirements":{"request":"跨馆调拨"},"objects":{},"metrics":{}}
    check = AsyncMock(return_value={"result":{"verified":{"数量":1}}})
    agent = {"name":"图书管理员","instructions":"查看馆藏","id":"librarian"}
    result = call(discuss(gateway,agent,"domain_plan",cfg,inputs,check))
    assert result["assignments"] == {"copy1":"west"}
    assert result["verified"] == {"数量":1}
