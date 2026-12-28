import asyncio
from copy import deepcopy
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from pydantic import ValidationError

from app import settings
from app.delivery_contract import Registry
from app.delivery_runtime import DeliveryRuntime
from app.delivery_tasks import adapt_plan
from app.planning import Breakdown
from app.shelter import proposal, shortage
from app.store import Store


@pytest.fixture
def flood():
    return json.loads((settings.ROOT / "data/scene-packages/flood-shelter.json").read_text())


def test_shortage_and_two_reproducible_plans(flood):
    before = deepcopy(flood)
    assert shortage(flood) is None
    gap = shortage(flood, True)
    assert gap == dict(closed="s1", site="体育馆", need=9, capacity=7, gap=2)
    for key, total, ids in [("priority", 14, {"h1","h2","h4","h5"}), ("small", 10, {"h2","h3","h5","h7"})]:
        result = proposal(flood, gap, key, {"id":"expert","name":"专家"})
        assert result["served"] == total
        assert set(result["assignments"]) == ids
        assert "s1" not in result["assignments"].values()
    assert flood == before
    for site in flood["objects"]:
        if site["type"] == "shelter":
            site["properties"]["capacity"] = 20
    with pytest.raises(ValueError, match="未形成缺口"):
        shortage(flood, True)


def test_dynamic_edges_are_validated_and_role_scoped(tmp_path):
    registry = Registry(Store(tmp_path/"workbench.db"))
    registry.seed()
    agents = registry.members(registry.store.record("team","team-shelter-allocation")["agent_ids"])
    runtime = DeliveryRuntime(registry.store, registry, None)
    base = runtime.plan("shelter-allocation","演练",agents)
    spec = dict(tasks=["核对来源"], acceptance=["逐户对照"], source_first=True, review=True, reason="多约束")
    with pytest.raises(ValidationError):
        Breakdown.model_validate({**spec, "agent_id":"untrusted"})
    nodes = {t["task_id"]: t for t in adapt_plan(base,agents,True,spec)["tasks"]}
    assert len(nodes) == 11
    assert nodes["objects"]["depends_on"] == ["requirements","sources"]
    assert nodes["priority"]["agent_id"] == nodes["objects"]["agent_id"]
    assert nodes["small"]["agent_id"] == nodes["metrics"]["agent_id"]
    assert nodes["review"]["agent_id"] == nodes["quality"]["agent_id"]
    assert "review" in nodes["implementation"]["input_refs"]
    normal = adapt_plan(base,agents,None,dict(review=False,source_first=False))
    assert len(normal["tasks"]) == 8
    assert next(t for t in normal["tasks"] if t["task_id"]=="objects")["depends_on"] == ["requirements"]


@pytest.mark.parametrize("mode,actor,expected", [
    ("human","local-user",1), ("human","automated-test",0), ("human","delegated",0), ("rule","rule-arbiter",0),
])
def test_arbitration_survives_restart_and_redo(tmp_path, flood, mode, actor, expected):
    store = Store(tmp_path/"app.db")
    runtime = DeliveryRuntime(store,None,None)
    gap = shortage(flood,True)
    run = store.create_run("flood-shelter","测试紧张场景",mode)
    store.artifact(run,"metrics",{"shortage":gap,"requires_decision":True},"metrics",["public"])
    for key in ("priority","small"):
        option = proposal(flood,gap,key,{"id":key,"name":key})
        store.artifact(run,key,option,key,["public"])
    assert asyncio.run(runtime.maybe_arbitrate(store.get_run(run))) == (mode == "human")
    conflict, = store.conflicts(run)
    if mode == "human":
        assert store.run_status(run) == "waiting_decision"
        store.decide(run,conflict["id"],dict(operator=actor,option_id="small",rationale="测试"))
    else:
        assert conflict["decision"]["option_id"] == "priority"
    assert store.metrics(run)["human_interventions"] == expected
    restarted = DeliveryRuntime(Store(store.path),None,None)
    assert not asyncio.run(restarted.maybe_arbitrate(store.get_run(run)))
    assert len(store.conflicts(run)) == 1
    store.update_run(run,status="completed",plan={"tasks":[
        {"task_id":"priority","depends_on":[]},{"task_id":"design","depends_on":["priority"]}]})
    restarted.redo(run,"priority")
    assert store.conflicts(run)[0]["status"] == "superseded"
    assert store.task_state(run, "design")["status"] == "invalidated"
    assert store.metrics(run)["human_interventions"] == expected + 1


def test_product_model_supplies_routing_and_keeps_scene_rules():
    model = SimpleNamespace(json=AsyncMock(return_value={
        "tasks":["核验来源"], "acceptance":["可追溯"], "source_first": True,"review":False,"reason":"来源优先",
    }))
    runtime = DeliveryRuntime(None,None,SimpleNamespace(call=None),model)
    result = asyncio.run(runtime.perform({"scene_kind":"supply-impact","adaptive":True,
        "delivery":{"acceptance":["保留场景条件"]}}, {"id":"product","instructions":"拆解需求"},
        {"task_id":"requirements","output_schema":"RequirementSpec"}, "run", {"requirement":"逐项核对材料"}))
    assert result["routing"]["source_first"] and result["criteria"] == ["可追溯"]
    assert result["acceptance"] == ["保留场景条件"]


def test_truncated_script_is_regenerated_with_diagnostic():
    gateway = SimpleNamespace(complete=AsyncMock(return_value="const ok = true;"))
    tool = AsyncMock(return_value={"files":["src/app.js"]})
    runtime = DeliveryRuntime(None,None,None,gateway)
    asyncio.run(runtime.write_js({}, "shelter-allocation", {"instructions":"实现记录列表"},
        {"requirement":"查看记录", "design":{}, "previous_diagnostics":{"error":"['Unexpected end of input']"}},
        {"objects":[{"id":"doc-1", "type":"entry"}], "links":[]}, tool))
    assert "重新生成精简完整" in gateway.complete.await_args.args[1]
    assert [call.args[0] for call in tool.await_args_list] == ["repo_apply_patch"]


def test_unregistered_domain_uses_package_team_and_workspace(tmp_path):
    from app.delivery_contract import capability
    from app.delivery_runtime import developer_data_example

    package = json.loads((settings.ROOT / "tests/fixtures/catalog.json").read_text())["workspace"]
    scene = package["scene"]
    registry = Registry(Store(tmp_path/"workbench.db"))
    registry.seed()
    kind = capability(scene)
    team, agents = registry.resolve_team(scene)
    assert team["name"] == "馆藏分析小组"
    plan = DeliveryRuntime(registry.store, registry, None).plan(kind, scene["delivery"]["requirement"], agents)
    assert next(t for t in plan["tasks"] if t["task_id"] == "objects")["agent_id"] == "library-expert"
    package["objects"].insert(0, {"type":"other", "id":"unrelated"})
    assert developer_data_example(kind, package)["record_view"]["object_type"] == "holding"
    scene["delivery"].pop("workspace")
    with pytest.raises(ValueError, match="未注册"):
        capability(scene)
