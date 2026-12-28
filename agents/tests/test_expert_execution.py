import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from app.expert_execution import DomainEvidence, MAX_BATCH, MAX_ROUNDS, OBJECTS, RELATED, SNAPSHOT, run_domain_expert
from app.model_gateway import EmptyCompletion


def instance(key, kind):
    return {"id": key, "type": kind, "name": key, "properties": {}}


FIGURES = [instance("f1", "figure"), instance("f2", "figure")]
DOC = instance("document", "source")
SNAP = {"models": [{"objects": [{"id": "figure", "name": "图件"}, {"id": "source", "name": "来源"}]}],
        "objects": [*FIGURES, DOC]}
AGENT = {"instructions": "逐幅核验", "tools": [SNAPSHOT, OBJECTS, RELATED]}


def query(name, **args):
    return {"tool": name, "arguments": args}


@pytest.mark.parametrize("instructions,ids", [("只核验第一幅图", ["f1"]), ("逐幅核验", ["f1", "f2"])])
def test_role_instructions_drive_real_tool_dispatch_and_grounded_delivery(instructions, ids):
    calls, requests = [], []
    async def tool(name, **args):
        calls.append((name, args))
        if name == SNAPSHOT:
            return SNAP
        if name == OBJECTS:
            return FIGURES
        key = args["object_id"]
        return {"objects": [DOC], "links": [{"id": "source-"+key, "type": "published-in",
                                             "source": key, "target": DOC["id"]}]}

    async def answer(system, user, _):
        assert instructions in system and "公开资料" in user and "图号" in user
        requests.append(user)
        if len(requests) == 1:
            return {"calls": [query(OBJECTS, type="figure")]}
        if len(requests) == 2:
            assert "f2" in user
            selected = ["f1", "f2"] if "逐幅" in system else ["f1"]
            return {"calls": [query(RELATED, object_id=item) for item in selected]}
        return {"done": True, "type": "figure", "target": ",".join(ids)}

    result = asyncio.run(run_domain_expert({**AGENT, "instructions": instructions}, "公开资料", "图号",
                                          tool, SimpleNamespace(json=answer)))
    assert calls == [(SNAPSHOT, {}), (OBJECTS, {"type": "figure"}), *[(RELATED, {"object_id": key}) for key in ids]]
    assert result["checked_ids"] == ids
    assert result["count"] == 2 and result["target"] == "f1"
    assert result["related"]["objects"] == [DOC]
    assert [link["source"] for link in result["links"]] == ids


def test_large_read_batch_pages_in_model_order_without_losing_evidence():
    rows = [instance(f"f{i}", "figure") for i in range(MAX_BATCH + 2)]
    actions = [query(RELATED, object_id=row["id"]) for row in rows]
    tool = AsyncMock(side_effect=[{**SNAP,"objects":rows}, rows] + [{"objects":[], "links":[]}] * len(rows))
    gateway = SimpleNamespace(json=AsyncMock(side_effect=[
        {"calls":[query(OBJECTS, type="figure")]}, {"calls":actions},
        {"calls":actions}, {"done":True, "type":"figure","target":"f0"},
    ]))
    result = asyncio.run(run_domain_expert(AGENT, "完整核对", "", tool, gateway))
    calls = gateway.json.await_args_list
    assert f"每轮最多提交 {MAX_BATCH} 项" in calls[0].args[0]
    assert "unexecuted" in calls[2].args[1] and "仅执行前" in calls[2].args[1]
    assert result["checked_ids"] == [row["id"] for row in rows]
    assert tool.await_count == len(rows)+2


def test_invalid_tail_of_large_request_blocks_entire_batch():
    rows = [instance(f"f{i}", "figure") for i in range(MAX_BATCH)]
    actions = [query(RELATED, object_id=row["id"]) for row in rows] + [query("repo_apply_patch", files={})]
    tool = AsyncMock(side_effect=[{**SNAP,"objects":rows}, rows, {"objects":[], "links":[]}])
    gateway = SimpleNamespace(json=AsyncMock(side_effect=[
        {"calls":[query(OBJECTS, type="figure")]}, {"calls":actions},
        {"done":True, "type":"figure","target":"f1"},
    ]))
    result = asyncio.run(run_domain_expert(AGENT, "核对", "", tool, gateway))
    assert result["checked_ids"] == ["f1"] and tool.await_count == 3


def test_no_tool_is_imputed_when_model_returns_no_query_body():
    gateway = SimpleNamespace(json=AsyncMock(side_effect=[
        EmptyCompletion(), {"calls":[query(OBJECTS, type="figure")]},
        {"done":True, "type":"figure", "target":"f2"},
    ]))
    tool = AsyncMock(side_effect=[SNAP, FIGURES, {"objects":[], "links":[]}])
    result = asyncio.run(run_domain_expert(AGENT, "核对", "", tool, gateway))
    assert result["checked_ids"] == ["f2"] and tool.await_count == 3
    assert "上次没有查询正文" in gateway.json.await_args_list[1].args[1]
    blocked = SimpleNamespace(json=AsyncMock(side_effect=RuntimeError("upstream failed")))
    with pytest.raises(RuntimeError, match="upstream failed"):
        asyncio.run(run_domain_expert(AGENT,"核对","",AsyncMock(return_value=SNAP),blocked))
    assert blocked.json.await_count == 1


def test_unapproved_tool_and_fabricated_target_never_reach_mcp():
    attempts = [{"calls": [query("repo_apply_patch", files={})]},
                {"calls": [query(RELATED, object_id="fabricated")]}]
    gateway = SimpleNamespace(json=AsyncMock(side_effect=attempts*(MAX_ROUNDS//2)))
    tool = AsyncMock(return_value=SNAP)
    with pytest.raises(ValueError, match="上限"):
        asyncio.run(run_domain_expert(AGENT, "核对", "", tool, gateway))
    tool.assert_awaited_once_with(SNAPSHOT)
    assert gateway.json.await_count == MAX_ROUNDS


def test_target_can_be_a_related_institution_but_must_connect_to_queried_rows():
    evidence = DomainEvidence(SNAP)
    evidence.remember(OBJECTS, {"type": "figure"}, FIGURES)
    evidence.remember(RELATED, {"object_id": "document"}, {"objects": [], "links": []})
    with pytest.raises(ValueError, match=RELATED):
        evidence.contract(["figure"], ["document"])
    evidence.remember(RELATED, {"object_id": "document"}, {
        "objects": [FIGURES[1]], "links": [{"id": "edge", "type": "published-in", "source": "f2", "target": "document"}]})
    assert evidence.contract(["figure"], ["document"])["target"] == "document"
    assert evidence.contract(*evidence.selection({"done": True}))["target"] == "document"
    with pytest.raises(ValueError, match="未查询"):
        evidence.selection({"type": "figure", "target": "imaginary"})


def test_early_completion_with_multiple_types_fetches_only_model_selected_evidence():
    gateway = SimpleNamespace(json=AsyncMock(side_effect=[
        {"calls": [query(OBJECTS, type="figure"), query(OBJECTS, type="source")]},
        {"done": True, "type": "figure, source", "target": "f2, document"},
    ]))
    edge = {"id": "edge", "type": "source-of", "source": "document", "target": "f2"}
    tool = AsyncMock(side_effect=[SNAP, FIGURES, [DOC], {"objects": [DOC], "links": [edge]},
                                 {"objects": [FIGURES[1]], "links": [edge]}])
    result = asyncio.run(run_domain_expert(AGENT, "核对资料", "", tool, gateway))
    assert [call.kwargs.get("object_id") for call in tool.await_args_list if call.args == (RELATED,)] == ["f2", "document"]
    assert result["checked_ids"] == ["f2", "document"] and result["target"] == "f2"
    assert result["queried_counts"] == {"figure": 2, "source": 1}


def test_complete_a_type_discovered_through_a_relation():
    gateway = SimpleNamespace(json=AsyncMock(side_effect=[
        {"calls": [query(OBJECTS, type="figure")]},
        {"calls": [query(RELATED, object_id="f1")]},
        {"done": True, "type": "source", "target": "document"},
    ]))
    edge = {"id":"edge", "type":"source-of", "source":"document", "target":"f1"}
    tool = AsyncMock(side_effect=[SNAP, FIGURES, {"objects":[DOC], "links":[edge]}, [DOC],
                                 {"objects":[FIGURES[0]], "links":[edge]}])
    result = asyncio.run(run_domain_expert(AGENT, "检查关联类型", "", tool, gateway))
    assert result["type"] == "source" and result["checked_ids"] == ["f1","document"]
    assert tool.await_args_list[3].kwargs == {"type":"source"}
