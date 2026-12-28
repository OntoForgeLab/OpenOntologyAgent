import asyncio
import json
from unittest.mock import AsyncMock

import pytest

from app import settings
from app.delivery_contract import CAPABILITIES, AgentInput, Registry, TeamInput
from app.delivery_runtime import DeliveryRuntime
from app.schemas import RunCreate
from app.store import Store


def test_published_scene_teams_cover_their_research_tasks(tmp_path):
    store = Store(tmp_path / "agents.db")
    registry = Registry(store)
    registry.seed()
    runtime = DeliveryRuntime(store, registry, tools=None, model=None)

    base = store.record("team", "team-base")
    assert base["kind"] == "base"
    assert set(base["agent_ids"]) == {"product", "architect", "frontend", "developer", "tester"}
    assert all(agent["preset"] and agent["role_group"] == "engineering"
               for agent in registry.members(base["agent_ids"]))

    presets = {kind: {"name":name,"team_id":"team-" + kind}
               for kind, (name, _) in CAPABILITIES.items()}
    experts = {kind:expert for kind, (_,expert) in CAPABILITIES.items()}
    team_ids = [presets[scene]["team_id"] for scene in experts]
    assert len(set(team_ids)) == len(experts)
    for scene, domain_expert in experts.items():
        team = store.record("team", presets[scene]["team_id"])
        assert team["kind"] == "scenario"
        expected = {
            "requirements": "product", "design": "architect", "shell": "frontend", "implementation": "developer",
            "quality": "tester", "sources": "source-review", "metrics": "metrics",
            "objects": domain_expert,
        }
        members = registry.members(team["agent_ids"])
        assert {member["id"] for member in members} == set(expected.values())
        assert {member["id"] for member in members if member["role_group"] == "specialist"} == {
            domain_expert, "metrics", "source-review",
        }
        tasks = runtime.plan(scene, presets[scene]["name"], members)["tasks"]
        assert {task["task_id"]: task["agent_id"] for task in tasks} == expected
        steps = {member["id"]: member["work_steps"] for member in members}
        for task in tasks:
            step = next(s for s in steps[task["agent_id"]] if s["task_id"] == task["task_id"])
            assert step["output"] == task["output_schema"]
            assert step["next_tasks"] == [t["name"] for t in tasks if task["task_id"] in t["depends_on"]]
        assert {"RequirementSpec", "SourceEvidence", "DomainContract", "MetricContract"} <= set(steps["architect"][0]["input_refs"])


def test_edited_team_and_frozen_run_survive_reseeding(tmp_path, monkeypatch):
    database = tmp_path / "agents.db"
    monkeypatch.setattr(settings, "RUNS", tmp_path / "runs")
    store = Store(database)
    registry = Registry(store)
    registry.seed()
    original = store.record("team", "team-service-recovery")
    scene = {"id": "service-recovery", "kind": "service-recovery", "revision": "published-1",
             "data_snapshot": "data-1", "team_id": original["id"]}
    task_input = RunCreate(requirement="核对图件关联的两次采集观测", scene_revision=scene["revision"])
    runtime = DeliveryRuntime(store, registry, tools=None, model=None)
    snapshot = AsyncMock(return_value={"scene": scene})
    monkeypatch.setattr(runtime, "get_snapshot", snapshot)
    first_run = asyncio.run(runtime.create(scene["id"], task_input))
    snapshot.assert_awaited_once_with(scene["id"], scene["revision"], for_run=True)

    definition = AgentInput(
        id="photo-curator", name="公开遥感图件核验专家", instructions="查找原始图件对应的采集观测。",
        tools=["ontology_get_snapshot", "ontology_query_objects", "ontology_get_related"],
        outputs=["DomainContract"], specialties=["service-recovery"],
    )
    custom = registry.save_agent(definition.id, definition, create=True)
    assert not custom["preset"] and custom["role_group"] == "specialist"
    updated = registry.save_team(original["id"], TeamInput(
        name="图件复核团队", version=original["version"], agent_ids=[
            *[member for member in original["agent_ids"] if member != "recovery-expert"],
            "supply-expert", custom["id"],
        ],
    ), create=False)
    assert updated["version"] == original["version"] + 1
    with pytest.raises(ValueError, match="已有新版本"):
        registry.save_team(original["id"], TeamInput(name="旧编辑", agent_ids=original["agent_ids"],
                                                     version=original["version"]), create=False)
    bound, candidates = registry.resolve_team(scene)
    assert bound["version"] == updated["version"]
    advice = registry.recommend("service-recovery", "核对图件采集观测", candidates)
    assert next(member for member in advice["members"] if "DomainContract" in member["deliverables"])["agent_id"] == custom["id"]
    second_run = asyncio.run(runtime.create(scene["id"], task_input))
    members = registry.members(updated["agent_ids"])
    supply_plan = runtime.plan("supply-impact", "复核样品发放记录", members)
    assert next(task["agent_id"] for task in supply_plan["tasks"] if task["task_id"] == "objects") == "supply-expert"

    registry.save_agent(custom["id"], definition.model_copy(update={"instructions": "补充核验发布日期。"}), create=False)
    restarted = Store(database)
    Registry(restarted).seed()
    assert restarted.record("team", original["id"]) == updated
    assert restarted.record("team", original["id"], original["version"]) == original
    assert restarted.record("agent", custom["id"])["instructions"] == "补充核验发布日期。"
    # 新库首次 seed 就带前端开发专家；已存在的旧库由下面的迁移用例覆盖。
    assert restarted.record("team", "team-supply-impact")["version"] == 1
    assert "frontend" in restarted.record("team", "team-supply-impact")["agent_ids"]
    Registry(restarted).seed()
    assert restarted.record("team", "team-supply-impact")["version"] == 1
    for run_id, expected_team, expected_expert in [
        (first_run, original, "recovery-expert"), (second_run, updated, custom["id"]),
    ]:
        run = restarted.get_run(run_id)
        assert run["scene_revision"] == scene["revision"]
        frozen = run["team_snapshot"]
        assert (frozen["id"], frozen["version"], frozen["agent_ids"]) == (
            expected_team["id"], expected_team["version"], expected_team["agent_ids"],
        )
        assert next(task["agent_id"] for task in run["plan"]["tasks"] if task["task_id"] == "objects") == expected_expert
    historical_agents = restarted.get_run(second_run)["team_snapshot"]["agents"]
    assert next(agent for agent in historical_agents if agent["id"] == custom["id"]) == custom


def test_preset_team_gains_frontend_once(tmp_path):
    store = Store(tmp_path / "legacy.db")
    store.seed_record("team", "team-base", {
        "id": "team-base", "name": "基础研发团队", "kind": "base",
        "agent_ids": ["product", "architect", "developer", "tester"],
    })
    registry = Registry(store)
    registry.seed()
    base = store.record("team", "team-base")
    assert base["version"] == 2
    assert "frontend" in base["agent_ids"]
    registry.seed()
    assert store.record("team", "team-base")["version"] == 2


def test_scene_embedded_team_gains_missing_baseline_roles(tmp_path):
    """A scene package published before the frontend role still runs the shell stage."""
    store = Store(tmp_path / "scene-team.db")
    registry = Registry(store)
    registry.seed()
    scene = {
        "id": "supply-rubber", "kind": "supply-impact", "team_id": "team-supply-impact",
        "delivery": {"specialty": "supply-impact", "team": {
            "id": "team-supply-impact", "name": "产业与供应链研发团队",
            "agent_ids": ["product", "architect", "developer", "tester", "supply-expert",
                          "metrics", "source-review"],
        }},
    }
    team, agents = registry.resolve_team(scene)
    assert team["id"] == "team-supply-impact"
    assert {"product", "architect", "frontend", "developer", "tester"} <= {agent["id"] for agent in agents}
    # The stage is only dropped when the role is genuinely unavailable.
    runtime = DeliveryRuntime(store, registry, tools=None, model=None)
    tasks = {task["task_id"]: task["agent_id"] for task in runtime.plan("supply-impact", "生成仓库看板", agents)["tasks"]}
    assert tasks["shell"] == "frontend"


def test_list_runs_projects_initial_scene_revision_and_preserves_legacy_runs(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "RUNS", tmp_path)
    store = Store(tmp_path / "runs.db")
    pinned = store.create_run("service-recovery", "核对图件的版本", "rule", {"scene_revision": "published-v1"})
    legacy = store.create_run("service-recovery", "旧任务", "rule")
    store.save_record("run_config", pinned, {"scene_revision": "later-record"})
    indexed = {row["id"]: row for row in store.list_runs()}
    assert indexed[pinned]["scene_revision"] == "published-v1"
    assert indexed[legacy]["scene_revision"] is None


def test_uploaded_expert_follows_recommendation_to_a2a(tmp_path, monkeypatch):
    from app import main
    import httpx

    store = Store(tmp_path / "imported.db")
    registry = Registry(store)
    registry.seed()
    role_id = "local-continuity-expert"
    role = {**store.record("agent", "recovery-expert"), "id":role_id, "name":"外部资料包专家", "preset":False}
    ids = ["product", "architect", "developer", "tester", "source-review", "metrics", role_id]
    scene = {"id":"custom-school", "kind":"service-recovery", "name":"教学服务评估",
             "revision":"v4", "team_id":"imported-team",
             "delivery":{"capability":"service-recovery","team":{"id":"imported-team","name":"导入团队","agent_ids":ids},
                         "agents":[role]}}
    monkeypatch.setattr(settings, "RUNS", tmp_path / "runs")
    runtime = DeliveryRuntime(store, registry, tools=None)
    monkeypatch.setattr(runtime, "get_snapshot", AsyncMock(return_value={"scene":scene}))
    monkeypatch.setattr(main, "runtime", runtime)
    monkeypatch.setattr(main, "store", store)
    monkeypatch.setattr(main, "AUTH_USER", None)
    monkeypatch.setattr(main, "AUTH_PASSWORD", None)
    agent = registry.resolve_team(scene)[1][-1]
    assert agent["id"] == role_id
    advice = registry.recommend(scene["kind"], "评估教学服务", registry.resolve_team(scene)[1])
    selected = [a["agent_id"] for a in advice["members"]]
    assert role_id in selected
    input_ = RunCreate(requirement="评估教学可及性的变化", agent_ids=selected)
    run_id = asyncio.run(runtime.create(scene["id"], input_))
    assert role_id in [a["id"] for a in store.get_run(run_id)["team_snapshot"]["agents"]]
    assert store.record("agent", role_id) is None

    async def finish_worker(rid, task, attempt, message_id):
        store.save_task_state(rid, task["task_id"], attempt=attempt, status="completed", message_id=message_id)
    async def dispatch():
        store.update_run(run_id, status="running")
        runtime.worker = finish_worker
        async with httpx.AsyncClient(base_url="http://test", transport=httpx.ASGITransport(app=main.app)) as client:
            response = await client.get(f"/a2a/{role_id}/.well-known/agent-card.json", params={"run_id":run_id})
            assert response.json()["name"] == "外部资料包专家"
            task = next(t for t in store.get_run(run_id)["plan"]["tasks"] if t["agent_id"] == role_id)
            await runtime.send(client, run_id, task)
            assert store.task_state(run_id, task["task_id"])["status"] == "completed"

    asyncio.run(dispatch())
