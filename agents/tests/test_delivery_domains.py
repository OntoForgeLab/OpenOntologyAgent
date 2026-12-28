import asyncio
import json
from pathlib import Path
import sys
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app import settings
from app.delivery_runtime import DeliveryRuntime, apply_source_edits, dependency_fields


def test_repair_sends_the_failed_implementation_and_diagnostic_to_developer():
    failing = "function render() { refreshDateFilter(); }"
    model = SimpleNamespace(json=AsyncMock(return_value={"edits": [{"before": "refreshDateFilter();", "after": ""}]}))
    tool = AsyncMock(side_effect=[{"text": failing}, {"files": ["src/app.js"]}])
    runtime = DeliveryRuntime(None, None, None, model)
    asyncio.run(runtime.write_js(
        {"scenario_note": "时间口径"}, "service-recovery", {"instructions": "开发记录查询"},
        {"requirement": "按日期筛选", "design": {}, "previous_diagnostics": {"error": "date selection was reset"}},
        {"objects": [{"id":"day-1", "type":"entry"}], "links": []}, tool,
    ))
    prompt = model.json.await_args.args[1]
    assert failing in prompt and "date selection was reset" in prompt
    assert tool.await_args_list[0].args == ("repo_read",)
    assert tool.await_args_list[0].kwargs == {"path": "src/app.js"}
    assert tool.await_args_list[1].kwargs["files"] == {"src/app.js": "function render() {  }\n"}


def test_repair_rejects_ambiguous_matches():
    with pytest.raises(ValueError):
        apply_source_edits("draw(); draw();", [{"before": "draw();", "after": "update();"}])


def perform(runtime, output, config, inputs=None):
    return asyncio.run(runtime.perform(config, {"id": "tester"}, {"task_id": output, "output_schema": output},
                                       "run-check", inputs or {}))


@pytest.mark.parametrize("metrics,expected_call", [
    ([], None),
    ([{"id":"sample-count","kind":"count"}], {"metric_id":"sample-count"}),
    ([{"id":"sample-people","group_link_type":"includes-batch"}],
     {"metric_id":"sample-people","group_object_id":"sample-group"}),
])
def test_metrics_follow_published_subset(tmp_path, monkeypatch, metrics, expected_call):
    monkeypatch.setattr(settings, "RUNS", tmp_path)
    path = tmp_path / "run-check/workspace/data/snapshot.json"
    path.parent.mkdir(parents=True)
    path.write_text(json.dumps({"objects":[{"id":"sample-group","type":"example-group","properties":{}}],"metrics":metrics}))
    calls = []

    async def call(run_id, task, agent, tool, args):
        assert tool == "ontology_query_metrics"
        calls.append(args)
        return {"model_revision":"selected","value":7,"unit":"条"}

    runtime = DeliveryRuntime(None, None, SimpleNamespace(call=call), None)
    out = perform(runtime, "MetricContract", {"scene_kind":"supply-impact","scene_revision":"selected", "delivery":{"group_object_id":"sample-group"}})
    assert calls == ([expected_call] if expected_call else [])
    assert out["group_object_id"] == (expected_call or {}).get("group_object_id")
    result = json.loads(path.read_text())
    if not expected_call:
        assert out["verified_result"] is None
    elif "group_object_id" in expected_call:
        assert result["grouped_metric_results"]["sample-people"]["sample-group"]["value"] == 7
    else:
        assert result["metric_results"]["sample-count"]["value"] == 7


def test_design_transmits_verified_evidence_summary():
    runtime = DeliveryRuntime(None, None, SimpleNamespace(call=None), None)
    design = perform(runtime,"ArchitectureSpec",{"scene_kind":"example"},{
        "requirement":"比较来源","requirements":{"scenario":"图件核对","scope":"比对图件"},
        "sources":{"sources":[{"id":"report","name":"公告","private_body":"redacted"}]},
        "objects":{"type":"remote-figure","target":"fig","count":2,"examples":[],
                   "links":[{"type":"observed-by","source":"fig","target":"observation"}]},
        "metrics":{"metric_id":"count","verified_result":{"value":2,"unit":"次","object_refs":["observation"]}},
    })
    shared = dependency_fields("design",design)
    assert "evidence" not in shared
    verified = shared["verified_context"]
    assert verified["relation_types"] == ["observed-by"]
    assert verified["measure"] == {"value":2,"unit":"次"}
    assert verified["sources"] == [{"id":"report","name":"公告"}]
