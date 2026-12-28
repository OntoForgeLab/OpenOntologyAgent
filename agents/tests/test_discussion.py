import asyncio
import json
import runpy
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from app import settings
from app.delivery_runtime import DeliveryRuntime
from app.discussion import PROPOSALS, VOTES, discuss
from app.store import Store
from app.schemas import RunCreate
from pydantic import ValidationError


def load_package(scene):
    return json.loads((settings.ROOT / "data/scene-packages" / f"{scene}.json").read_text())


def test_function_inputs_are_data_only():
    request = {"requirement":"根据本轮实际条件提出处理建议","discuss":True}
    values = {"site":"east", "capacity":20, "open":False, "distance":2.5}
    assert RunCreate(**request, function_inputs=values).function_inputs == values
    for invalid in ({"operation":"prepare"}, {"plans":"override"}, {"nested":{"anything":1}}, {"bad key":1}):
        with pytest.raises(ValidationError):
            RunCreate(**request, function_inputs=invalid)


FUNCTIONS = settings.ROOT / "ontology/functions"
allocation = runpy.run_path(str(FUNCTIONS / "allocation.py"))["allocation"]
downstream = runpy.run_path(str(FUNCTIONS / "downstream.py"))["downstream"]
transfer = runpy.run_path(str(FUNCTIONS / "transfer.py"))["transfer"]


@pytest.mark.parametrize("function,partial,conditions,invalid", [
    (allocation, {"h1": "s2", "h2": "s2", "h4": "s3"}, {"closed_site_ids": ["s1"]}, {"h1": "s1"}),
    (transfer, {"copy1": "west"}, {}, {"copy3": "west"}),
])
def test_extra_rules_can_block_additions_but_cannot_relax_basic_constraints(function, partial, conditions, invalid):
    snapshot = (load_package("flood-shelter") if function is allocation else
                json.loads((settings.ROOT / "tests/fixtures/catalog.json").read_text())["transfer"])
    assert "附加条件" in function(snapshot, {"operation": "prepare", **conditions})["result"]["instructions"]
    args = {"operation": "validate", "proposal": {"assignments": partial}, **conditions}
    for fake in (None, False, True, "callback", {}):
        with pytest.raises(ValueError, match="闲置|余书"):
            function(snapshot, {**args, "_can_add": fake})
    probes = []

    def at_limit(plan, key, dest):
        assert plan == partial and key not in plan
        probes.append((key, dest))
        return len(plan) < len(partial)

    assert function(snapshot, {**args, "_can_add": at_limit})["result"]["served"] > 0
    assert probes
    candidate = probes[-1]
    with pytest.raises(ValueError, match="闲置|余书") as issue:
        function(snapshot, {**args, "_can_add": lambda plan, key, dest: (key, dest) == candidate})
    assert "可行 assignments 示例" not in str(issue.value)
    probes.clear()
    with pytest.raises(ValueError, match="无法入住|不可调拨"):
        function(snapshot, {**args, "_can_add": at_limit, "proposal": {"assignments": invalid}})
    assert not probes


def shelter_context(snapshot, closed):
    return allocation(snapshot, {"operation": "prepare", "closed_site_id": closed})["result"]["facts"]


def verify_placement(snapshot, closed, assignments):
    return allocation(snapshot, {"operation": "validate", "closed_site_id": closed,
                                 "proposal": {"assignments": assignments}})["result"]


async def validate(proposal, plans=None):
    try:
        return allocation(load_package("flood-shelter"), {"operation": "validate", "closed_site_id": "s1",
                                                          "proposal": proposal, "plans": plans})
    except ValueError as exc:
        return {"violation": str(exc)}


def supply_scope(snapshot):
    return downstream(snapshot, {"operation": "prepare"})["result"]["facts"]


@pytest.fixture
def config():
    pkg = load_package("flood-shelter")
    delivery = pkg["scene"]["delivery"]
    topic = {**delivery["discussion"], "topic": "整户安置"}
    contract = allocation(pkg, {"operation":"prepare", "closed_site_id":"s1"})["result"]
    return {"discussion":topic, "delivery":delivery, "business_rules":pkg["scene"]["business_rules"],
            "placement":contract["facts"], "function_contract":contract, "discussion_version":3,
            "scene_revision":"v1", "team_snapshot":{"agents":[]}}


def offer(assignments):
    return {"objective":"减少等待家庭","title":"整户安置", "rationale":"保留无障碍场所", "risk":"有人等待", "assignments":assignments}


def test_reference_retry_keeps_choice_and_requires_fresh_model_text(config):
    contract = config["function_contract"]
    mapping = {"h1":"s2", "h2":"s2"}
    contract["mapping_choices"] = {"P1":{"assignments":mapping}}
    revised = {k:v for k,v in offer({}).items() if k != "assignments"}
    revised["assignment_ref"] = "P1"
    invalid = {**revised, "rationale":"完成量最高"}
    gateway = SimpleNamespace(json=AsyncMock(side_effect=[invalid, revised]))
    check = AsyncMock(side_effect=[{"violation":"只能验证可行性"}, {"result":{"checked":True}}])
    result = asyncio.run(discuss(gateway, {"id":"expert","name":"专家","instructions":"自主选择"},
        "domain_plan",config,{"requirements":{"request":"提出方案"},"objects":{},"metrics":{}},check))
    system,body,_ = gateway.json.await_args.args
    assert "不对结果进行排序" in system and "完成量最高" not in body
    assert json.loads(body)["previous_submission"] == {"assignment_ref":"P1"}
    assert [call.args[0]["assignments"] for call in check.await_args_list] == [mapping,mapping]
    assert result["assignment_ref"] == "P1" and result["rationale"] == revised["rationale"] and result["checked"]


def test_independent_proposals_require_model_output_and_valid_placement(config):
    invalid = offer({"h1":"s1"})
    valid = offer({"h1":"s2","h2":"s2","h4":"s3","h7":"s3"})
    gateway = SimpleNamespace(json=AsyncMock(side_effect=[invalid,valid]))
    result = asyncio.run(discuss(gateway,{"id":"expert","name":"专家","instructions":"优先保障家庭"},
        "domain_plan",config,{"requirements":{"request":"整户安置"},"objects":{},"metrics":{}},validate))
    assert result["served"] == 15 and len(result["waiting"]) == 3
    assert result["assignments"] == valid["assignments"]
    prompt = json.loads(gateway.json.await_args.args[1])
    assert "validation_error" in prompt and "proposals" not in prompt
    assert prompt["previous_submission"] == invalid
    assert "focus" not in prompt and "domain_focus" not in prompt and "metric_focus" not in prompt
    assert result["objective"] == valid["objective"]
    assert "objective" in prompt["output_contract"]
    assert ["h4","h7"] in prompt["verified_facts"]["sites"]["s3"]["exact_fill_groups"]
    assert {"group": ["h4", "h5"], "spare": 1} in prompt["verified_facts"]["sites"]["s3"]["partial_groups"]
    assert config["placement"]["gap"] == 2


def test_repeated_invalid_output_never_generates_fallback(config):
    gateway = SimpleNamespace(json=AsyncMock(return_value=offer({"h1":"s3"})))
    with pytest.raises(ValueError,match="三次"):
        asyncio.run(discuss(gateway,{"id":"metrics","name":"指标","instructions":"比较方案"},
            "metric_plan",config,{"requirements":{"request":"安置"},"objects":{},"metrics":{}},validate))
    assert gateway.json.await_count == 3
    retried = json.loads(gateway.json.await_args.args[1])
    assert retried["previous_submission"] == {"assignments": {"h1":"s3"}}
    assert "全部文字" in gateway.json.await_args.args[0]


@pytest.mark.parametrize("mapping", [
    {"h1":"s1","h2":"s1","h7":"s1"},
    {"h1":"s1","h2":"s1","h3":"s1","h4":"s3","h5":"s3","h6":"s1","h7":"s1"},
])
def test_repair_examples_are_feasible_and_do_not_replace_the_submission(mapping):
    pkg = load_package("flood-shelter")
    facts = shelter_context(pkg, "s2")
    assert facts["gap"] == 0 and facts["total_people"] > facts["total_capacity"]
    original = mapping.copy()
    prefix = "可行 assignments 示例（任选或另拟）："
    with pytest.raises(ValueError, match=prefix) as info:
        verify_placement(pkg, "s2", mapping)
    assert mapping == original
    assert len(str(info.value)) <= 300
    examples = str(info.value).split(prefix, 1)[1].split("；")
    assert len(set(examples)) == len(examples) == 2
    changes = []
    for example in examples:
        assignment = json.loads(example)
        assert json.dumps(assignment, sort_keys=True, separators=(",", ":")) == example
        changes.append(sum(assignment.get(key) != mapping.get(key) for key in facts["homes"]))
        assert verify_placement(pkg, "s2", assignment)["served"] > 0
    assert changes == sorted(changes)


@pytest.mark.parametrize("mapping", [{"h1":"s2","h2":"s2","h3":"s2"},{"h1":"s3"},{"h8":"s3"},{}])
def test_infeasible_placements_rejected(config, mapping):
    with pytest.raises(ValueError):
        verify_placement(load_package("flood-shelter"),"s1",mapping)


def test_reviewer_cannot_invent_disagreement(config):
    first = {"preferred":"domain_plan","reason":"理由不同","conflict":True}
    gateway = SimpleNamespace(json=AsyncMock(side_effect=[first,{**first,"conflict":False,"reason":"结果一致"}]))
    same = offer({"h1":"s2","h2":"s2","h4":"s3","h5":"s3"})
    inputs = {"requirements":{"request":"比较分配"},"domain_plan":same,"metric_plan":same}
    plans = {key: inputs[key]["assignments"] for key in PROPOSALS}
    result = asyncio.run(discuss(gateway,{"instructions":"评审"},"mediation",config,inputs,lambda p:validate(p,plans)))
    assert not result["conflict"] and gateway.json.await_count == 2


@pytest.mark.parametrize("mode,disagree,expected", [
    ("human",False,None),("human",True,"open"),("vote",True,"metric_plan"),("rule",True,"domain_plan")])
def test_arbitration_uses_assessment_and_votes(tmp_path, config, mode, disagree, expected):
    store = Store(tmp_path/"runs.db")
    run = store.create_run("sample", "讨论当前交付方案", mode, config)
    for key in PROPOSALS:
        store.artifact(run,key,{"id":key,"title":key,"rationale":"不同考量"},key,["public"])
    store.artifact(run,"mediation",{"conflict":disagree,"preferred":"domain_plan","reason":"评审结论"},"architect",["public"])
    for i,key in enumerate(VOTES):
        store.artifact(run,key,{"preferred":"metric_plan" if i else "domain_plan"},key,["public"])
    runtime = DeliveryRuntime(store,None,None)
    for _ in range(2):
        assert asyncio.run(runtime.maybe_arbitrate(store.get_run(run))) == (expected == "open")
    conflicts = store.conflicts(run)
    if expected is None:
        assert not conflicts
    else:
        assert len(conflicts) == 1
        if expected == "open":
            assert store.run_status(run) == "waiting_decision"
        else:
            assert conflicts[0]["decision"]["option_id"] == expected
    assert store.metrics(run)["human_interventions"] == 0


def test_supply_counts_follow_verified_graph():
    pkg = load_package("supply-rubber")
    assert supply_scope(pkg) == {"下游候选企业数":38, "全库企业数":103}
    pkg["links"] = [edge for edge in pkg["links"] if edge["type"] != "subject"]
    assert supply_scope(pkg)["下游候选企业数"] == 0


def test_review_compares_pinned_households_and_keeps_votes_blind(config):
    from app.discussion import with_placement_changes
    first = offer({"h1": "s2", "h2": "s2", "h4": "s3", "h5": "s3"})
    second = offer({"h1": "s2", "h2": "s2", "h4": "s3", "h7": "s3"})
    inputs = {"requirements": {"request": "比较安置方式"}, "domain_plan": first, "metric_plan": second,
              "mediation": {"preferred": "metric_plan", "reason": "不应披露评审倾向", "conflict": True}}
    vote = {"preferred": "domain_plan", "reason": "希望尽量保障登记在前的家庭"}
    gateway = SimpleNamespace(json=AsyncMock(return_value=vote))
    plans = {key: inputs[key]["assignments"] for key in PROPOSALS}
    result = asyncio.run(discuss(gateway, {"instructions": "表决"}, "product_vote", config, inputs, lambda p:validate(p,plans)))
    assert result == vote
    prompt = json.loads(gateway.json.await_args.args[1])
    assert "mediation" not in prompt and "不应披露评审倾向" not in str(prompt)
    assert prompt["constraints"] == config["function_contract"]["review_instructions"]
    rows = prompt["changed_households"]
    assert [row["id"] for row in rows] == ["h5", "h7"]
    assert rows[0]["metric_plan"] is None and rows[0]["domain_plan"]["id"] == "s3"
    assert rows[1]["domain_plan"] is None and rows[1]["people"] == 3
    conflict = {"options": [dict(id="metric_plan", **second), dict(id="domain_plan", **first)]}
    assert with_placement_changes([conflict], config["placement"])[0]["changes"] == rows


def test_vote_plan_follows_latest_assessment_after_restart_and_redo(tmp_path, config):
    from app.delivery_contract import Registry
    store = Store(tmp_path / "test.db")
    registry = Registry(store)
    registry.seed()
    agents = registry.members(store.record("team", "team-shelter-allocation")["agent_ids"])
    config.update(adaptive=True, discussion_version=2, scene_kind="shelter-allocation", team_snapshot={"agents": agents})
    run = store.create_run("test", "按最新提案复核名单", "vote", config)
    store.artifact(run, "requirements", {"routing": {"review": True, "source_first": True}}, "product", ["public"])
    states = {"requirements": {"status": "completed"}}

    def refine():
        runtime = DeliveryRuntime(Store(store.path), registry, None)
        tasks = runtime.refine_plan(runtime.store.get_run(run), config, states)
        return {task["task_id"]: task for task in tasks}

    assert not set(refine()).intersection(VOTES)
    states["mediation"] = {"status": "completed"}
    for conflict in [False, True, False, True]:
        store.artifact(run, "mediation", {"conflict": conflict}, "architect", ["public"])
        tasks = refine()
        assert ("review" in tasks and "sources" in tasks["objects"]["depends_on"])
        expected = set(VOTES) if conflict else set()
        assert set(tasks).intersection(VOTES) == expected
        assert set(tasks["design"]["depends_on"]).intersection(VOTES) == expected
        assert tasks == refine()
    events = [e for e in store.events(run) if e["type"] == "vote_routing"]
    assert [e["payload"]["voting"] for e in events] == [False, True, False, True]


def test_replaced_data_drives_capacity_eligibility_and_placement():
    pkg = load_package("flood-shelter")
    rename = {"s1": "gym-east", "s2": "park", "s3": "hall", "h3": "family-901"}
    for obj in pkg["objects"]:
        if obj["id"] == "s2":
            obj["properties"]["capacity"] = 9
        if obj["id"] == "s3":
            obj["properties"]["capacity"] = 7
        obj["id"] = rename.get(obj["id"], obj["id"])
    for link in pkg["links"]:
        for field in ("source", "target"):
            link[field] = rename.get(link[field], link[field])
    with pytest.raises(ValueError, match="不存在"):
        shelter_context(pkg, "s1")
    context = shelter_context(pkg, "gym-east")
    assert context["gap"] == 0 and context["capacity"] == 9
    assert context["homes"]["family-901"]["allowed"] == ["park"]
    placements = {"h1": "park", "h2": "park", "family-901": "park", "h4": "hall", "h5": "hall"}
    assert verify_placement(pkg, "gym-east", placements)["served"] == 16
    with pytest.raises(ValueError, match="超出容量"):
        verify_placement(pkg, "gym-east", {"h4": "hall", "h7": "hall"})
    pkg["links"] = [link for link in pkg["links"] if not (
        link["type"] == "eligible" and link["source"] == "family-901" and link["target"] == "park")]
    restricted = shelter_context(pkg, "gym-east")
    with pytest.raises(ValueError, match="无法入住"):
        verify_placement(pkg, "gym-east", placements)


def test_gateway_errors_are_not_retried_as_proposal_errors(config):
    gateway = SimpleNamespace(json=AsyncMock(side_effect=[offer({"h1":"s1"}), ValueError("gateway unavailable")]))
    with pytest.raises(ValueError, match="gateway unavailable"):
        asyncio.run(discuss(gateway, {"name":"专家","instructions":"比较"}, "domain_plan", config,
                            {"requirements":{"request":"安排"},"objects":{},"metrics":{}},validate))
    assert gateway.json.await_count == 2


def test_checked_totals_are_independent_of_role_preference():
    plans = {"domain_plan":{"h1":"s2","h2":"s2","h6":"s3","h7":"s3"},
             "metric_plan":{"h1":"s2","h2":"s2","h4":"s3","h7":"s3"}}
    vote = {"preferred":"domain_plan","reason":"domain_plan 在安置人数与家庭数上均优于 metric_plan"}
    assert "核验人数" in asyncio.run(validate(vote, plans))["violation"]
    vote["reason"] = "选择保留空床的组合"
    assert asyncio.run(validate(vote, plans)) == {"result": {}}


def test_review_rank_order_and_separation_from_the_vote(config):
    contract = config["function_contract"]
    groups = contract["facts"]["priority_high_to_low"]
    assert [g["level"] for g in groups] == [3, 2, 1]
    assert "h5" in groups[1]["households"] and "h7" in groups[2]["households"]
    plans = {"domain_plan":{"h1":"s2","h2":"s2","h4":"s3","h5":"s3"},
             "metric_plan":{"h1":"s2","h2":"s2","h4":"s3","h7":"s3"}}
    vote = {"preferred":"metric_plan","reason":"h7 优先级高于 h5"}
    assert "3 > 2 > 1" in asyncio.run(validate(vote, plans))["violation"]
    facts = allocation(load_package("flood-shelter"), {"operation":"compare","plans":plans,"closed_site_id":"s1"})["result"]
    assert facts["安置人数更多的方案"] == "metric_plan"
    assert "h5 的登记优先级高于 h7" in facts["登记顺序比较"]
    assert "preferred" not in facts
    assert asyncio.run(validate({"preferred":"domain_plan","reason":"应优先保障高优先级家庭"}, plans)) == {"result": {}}
    assert asyncio.run(validate({"preferred":"metric_plan","reason":"虽然有顺位较高的家庭等待，但安置人数更多"}, plans)) == {"result": {}}
    for choice in plans:
        assert asyncio.run(validate({"preferred":choice,"reason":"选择更符合本轮目标的等待名单"}, plans)) == {"result": {}}


def test_reviewer_can_distinguish_total_from_candidate_count():
    pkg = load_package("supply-rubber")
    args = {"operation":"validate", "proposal":{"reason":"全库103家，下游候选38家"}}
    assert downstream(pkg, args) == {"result":{}}
    args["proposal"]["reason"] = "下游候选103家"
    with pytest.raises(ValueError, match="候选"):
        downstream(pkg, args)


@pytest.mark.parametrize("text", [
    "38家去重候选企业、103家全库企业", "全库企业总计 103 家，候选 38 家",
    "103 家（全库），38 家（候选）", "全库：103家；候选：38家",
    "全库中候选企业38家", "候选 38 家与全库 103 家", "38家候选与103家全库企业", "全库去重后103家",
])
def test_downstream_scope_in_both_word_orders(text):
    assert downstream(load_package("supply-rubber"), {"operation":"validate", "proposal":{"reason":text}}) == {"result":{}}


@pytest.mark.parametrize("text", [
    "全库38家", "候选103家", "全库中下游候选共103家", "38家全库企业", "103家候选企业",
    "全库103家，候选37家", "候选103家全库企业", "任意999家",
])
def test_scope_matching_never_credits_the_wrong_population(text):
    with pytest.raises(ValueError, match="候选"):
        downstream(load_package("supply-rubber"), {"operation":"validate", "proposal":{"reason":text}})
