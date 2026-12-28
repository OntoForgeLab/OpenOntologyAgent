import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from app.delivery_contract import AgentInput, Registry
from app.delivery_runtime import DeliveryRuntime, developer_data_example, record_view
from app.prompt_templates import TEMPLATE_CATALOG, expert_messages
from app.store import Store


def developer_input(**extra):
    return AgentInput(name="开发工程师", instructions="按角色约定实现", tools=["repo_read", "repo_apply_patch"],
                      outputs=["CodeChange"], **extra)


def test_legacy_role_defaults_and_persisted_templates(tmp_path):
    registry = Registry(Store(tmp_path / "agent.db"))
    registry.seed()
    original = next(agent for agent in registry.agents() if agent["id"] == "developer")
    assert original["prompt_templates"]["repair"] == TEMPLATE_CATALOG["repair"]["text"]
    overrides = {"developer_system": "你负责实现。", "generate": "本次交付 {{requirement}}"}
    updated = registry.save_agent("developer", developer_input(prompt_templates=overrides, version=1), False)
    assert updated["version"] == 2
    assert updated["prompt_templates"]["generate"] == overrides["generate"]
    # An older editor that does not send the new field must preserve the saved customization.
    edited = registry.save_agent("developer", developer_input(), False)
    assert edited["prompt_templates"] == updated["prompt_templates"]
    assert original["prompt_templates"]["generate"] != updated["prompt_templates"]["generate"]
    with pytest.raises(ValueError, match="未知变量"):
        registry.save_agent("developer", developer_input(prompt_templates={"generate":"{{unknown}}"}), False)


def test_first_generation_uses_actual_role_template_and_scene_rule():
    model = SimpleNamespace(complete=AsyncMock(return_value="const ok = true;"))
    tool = AsyncMock(return_value={"files": ["src/app.js"]})
    agent = {"instructions":"保留证据出处", "prompt_templates":{
        "developer_system":"此处是自定义系统消息", "generate":"{{requirement}}\n{{business_rules}}",
    }}
    runtime = DeliveryRuntime(None, None, None, model)
    asyncio.run(runtime.write_js({"business_rules":"列表按日期排列"}, "unregistered-example", agent,
        {"requirement":"需要显示 {{design}} 原样", "design":{"unused":True}}, {"objects":[{"id":"doc-1", "type":"entry"}], "links":[]}, tool))
    model.complete.assert_awaited_once_with(
        "此处是自定义系统消息\n保留证据出处", "需要显示 {{design}} 原样\n列表按日期排列", 7000)


def test_failed_patch_uses_configured_rewrite_message():
    model = SimpleNamespace(json=AsyncMock(return_value={"edits":[]}), complete=AsyncMock(return_value="const b = 1;"))
    tool = AsyncMock(side_effect=[{"text":"original"}, {"files":["src/app.js"]}])
    agent = {"instructions":"修复", "prompt_templates":{
        "developer_system":"系统", "repair":"局部 {{current_source}}", "rewrite":"整份 {{current_source}} {{diagnostics}}",
    }}
    inputs = {"requirement":"修复列表", "design":{}, "previous_diagnostics":{"error":"bad"}}
    asyncio.run(DeliveryRuntime(None, None, None, model).write_js(
        {"business_rules":""}, "unregistered-example", agent, inputs, {"objects":[{"id":"doc-1", "type":"entry"}], "links":[]}, tool))
    model.json.assert_awaited_once_with("系统\n修复", "局部 original", 3200)
    model.complete.assert_awaited_once_with("系统\n修复", '整份 original {"error": "bad"}', 7000)


def test_expert_template_uses_role_and_bound_evidence():
    agent = {"instructions":"遍历全部图件", "prompt_templates":{
        "expert_system":"使用授权工具", "expert":"{{business_rules}} {{tool_catalog}} {{observations}}",
    }}
    system, user = expert_messages(agent, "查询", "区分同名图件", ["read"], [{"id":"figure-01"}])
    assert system == "使用授权工具\n遍历全部图件"
    assert user == '区分同名图件 ["read"] [{"id": "figure-01"}]'


def test_optional_views_survive_generation_and_repair():
    assert "禁止使用 data-app-view" in TEMPLATE_CATALOG["frontend_shell"]["text"]
    for stage in ("generate", "repair", "rewrite"):
        text = TEMPLATE_CATALOG[stage]["text"]
        assert "默认不增加页签" in text
        assert "dataset.appView" in text and "document.body.append(section)" in text
        assert "唯一实现任务" not in text and "原始记录页只负责" not in text
        assert "snapshot.record_view.object_type" in text
    snapshot = {"objects":[{"id":"J", "type":"job"}, {"id":"H", "type":"hub", "properties":{"beds":8}}],
                "links":[], "verified_delivery":{"candidate":{"assignments":{"J":"H"}, "rows":[{"id":"J"}]}}}
    sample = developer_data_example("resource-dispatch", snapshot)
    assert sample["verified_delivery"] == snapshot["verified_delivery"]
    assert sample["objects"] == snapshot["objects"]


def test_developer_prompt_requires_the_verified_plan_mapping():
    # verify_delivery checks the allocation map rendered by the page, so every code
    # generation prompt has to demand the stable assignment contract.
    for stage in ("generate", "repair", "rewrite"):
        prompt = TEMPLATE_CATALOG[stage]["text"]
        assert "snapshot.verified_delivery.candidate.assignments" in prompt
        assert 'data-test="assignment"' in prompt and 'data-test="plan"' in prompt
        assert "candidate_ids" not in prompt
    assert "核验分配名单" in TEMPLATE_CATALOG["frontend_shell"]["text"]


def test_developer_example_resolves_every_link_including_incoming_and_foreign_types():
    records = [
        {"id":"image-a","type":"remote-figure"},
        {"id":"obs","type":"observation","properties":{"date":"2025-01-04"}},
        {"id":"comparison","type":"comparison-pair"},
        {"id":"unrelated","type":"observation"},
    ]
    edges = [
        {"source":"image-a","target":"obs","type":"observed-by"},
        {"source":"comparison","target":"image-a","type":"pair-figure"},
    ]
    example = developer_data_example("unregistered-example", {"objects":records, "links":edges})
    assert example["record_view"] == {"object_type":"remote-figure", "count":1}
    assert example["objects"] == records[:3]
    assert example["links"] == edges
    assert "{{data_example}}" in TEMPLATE_CATALOG["repair"]["text"]


def test_empty_developer_snapshot_cannot_silently_invent_a_primary_type():
    with pytest.raises(ValueError, match="没有实例"):
        developer_data_example("unregistered-example", {"objects":[], "links":[]})


def test_generator_and_repair_share_the_same_record_paths_for_an_expert_selected_type():
    from app.prompt_templates import developer_messages
    snapshot = {"objects":[{"id":f"a{i}", "type":"holding"} for i in range(6)],
                "record_view":{"object_type":"holding","count":6}, "links":[]}
    sample = developer_data_example("unregistered-example", snapshot)
    for stage in ("generate", "repair", "rewrite"):
        _, message = developer_messages({"instructions":"查询原始记录"}, stage,
                                        "列出资料", "", {}, sample, {}, "void 0")
        assert '"record_view": {"object_type": "holding", "count": 6}' in message
        assert '"primary_type"' not in message and '"primary_count"' not in message
        assert "snapshot.record_view.object_type" in message and "snapshot.record_view.count" in message
    assert len(sample["objects"]) == 3
    sample["record_view"]["count"] = 99
    assert snapshot["record_view"]["count"] == 6


def test_record_view_preserves_expert_type_and_expands_partial_query_to_full_record_set():
    snapshot = {"objects":[{"id":"unrelated", "type":"other"}] +
                [{"id":str(i), "type":"chosen"} for i in range(5)], "scene":{}, "links":[]}
    design = {"verified_context":{"primary_type":"chosen", "object_count":1}}
    snapshot["record_view"] = record_view(snapshot, design)
    assert snapshot["record_view"] == {"object_type":"chosen", "count":5}
    sample = developer_data_example("", snapshot)
    assert sample["record_view"] == snapshot["record_view"]
    assert "primary_type" not in sample and "primary_count" not in sample
    for stage in ("generate", "repair", "rewrite"):
        prompt = TEMPLATE_CATALOG[stage]["text"]
        assert "snapshot.record_view.object_type" in prompt and "snapshot.record_view.count" in prompt
        assert "primary_type" not in prompt and "primary_count" not in prompt
    assert len(sample["objects"]) == 3
    snapshot["scene"]["delivery"] = {"workspace":{"object_type":"other"}}
    assert record_view(snapshot, design) == {"object_type":"other", "count":1}
    snapshot["scene"]["delivery"]["workspace"]["object_type"] = "missing"
    with pytest.raises(ValueError, match="没有实例"):
        record_view(snapshot, design)
