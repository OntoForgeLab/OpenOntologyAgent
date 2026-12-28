"""Recalculate the shipped examples from packages, not workbench state or a real model."""

import asyncio
from copy import deepcopy
from hashlib import sha256
import io
import json
import runpy
import zipfile

from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import ValidationError
import pytest

from app import case_assistant, settings
from app.case_assistant import Question, View, evidence_for, ground_answer
from app.case_charts import chart_axes, compile_charts, comparison_record
from app.case_evidence import InvalidCase, MissingCase, read_application
from app.planning import Design, structured

SOURCE = settings.ROOT / "ontology/functions/dispatch.py"
dispatch = runpy.run_path(str(SOURCE))["dispatch"]


def package(scene="river-relief"):
    snapshot = json.loads((settings.ROOT / f"data/scene-packages/{scene}.json").read_text())
    snapshot["scene"]["revision"] = "published"
    snapshot["models"] = [
        json.loads((settings.ROOT / f"data/domain-models/{m}.json").read_text())
        for m in snapshot["scene"]["model_ids"]
    ]
    return snapshot


def prepare(snapshot, **conditions):
    return dispatch(snapshot, {"operation": "prepare", **conditions})["result"]


def offer(snapshot, plan, **conditions):
    return dispatch(snapshot, {"operation": "validate", "proposal": {"assignments": plan}, **conditions})["result"]


def application():
    s = package()
    contract = prepare(s, delay_minutes=5)
    plans = {}
    for plan, ref in zip(("domain_plan", "metric_plan"), contract["mapping_choices"]):
        assignments = contract["mapping_choices"][ref]["assignments"]
        plans[plan] = dict(id=plan, assignments=assignments, title="本轮提案", risk="可能延误",
                           objective="满足需求", proposer=plan, rationale="时间允许",
                           assignment_ref=ref, private_note="不应交付", **offer(s, assignments, delay_minutes=5))
    s["verified_delivery"] = {
        "candidate": plans["domain_plan"], "network": contract["network"], "inputs": {"delay_minutes": 5},
        "function": {"code": "dispatch", "revision": sha256(SOURCE.read_bytes()).hexdigest()},
    }
    decision = {"operator": "agent-vote", "option_id": "domain_plan", "rationale": "三位评审投票", "private": "隐藏"}
    s["case_comparison"] = comparison_record(decision, plans, ["domain_plan", "metric_plan", "domain_plan"])
    s["analysis_charts"] = compile_charts(chart_axes(s), [
        {"axis": key, "measure": "count", "style": "bars", "sort": "desc"} for key in ["G1", "G2"]
    ])
    return s


@pytest.mark.parametrize("scene,total,unit", [("river-relief", 53, "人"), ("bay-coldchain", 107, "托")])
def test_live_choices_recalculate_without_mutating_source(scene, total, unit):
    s = package(scene)
    original = deepcopy(s)
    d = prepare(s)
    assert s["scene"]["delivery"]["dispatch"]["unit"] == unit
    assert len(d["mapping_choices"]) >= 2
    assert sum(job["qty"] for job in d["network"]["jobs"].values()) == total
    for choice in d["mapping_choices"].values():
        calculated = offer(s, choice["assignments"])
        stats = calculated["verified"]
        assert choice["核算"] == stats
        assert stats["完成量"] + stats["待分配量"] == total
        assert sum(row["measures"][f"已分配量（{unit}）"] for row in calculated["rows"]) == stats["完成量"]
    assert original == s
    with pytest.raises(ValueError, match="追加"):
        offer(s, {})
    grouped = s["scene"]["delivery"]["dispatch"]
    grouped["fill"] = False
    assert offer(s, {})["served"] == 0
    grouped["together"] = False
    assert len(prepare(s)["network"]["jobs"]) == sum(o["type"] == "job" for o in s["objects"])


def test_reserve_capacity_mapping_and_match_operators_are_data():
    s = package()
    policy = s["scene"]["delivery"]["dispatch"]
    base = prepare(s)
    assert "H2" in base["network"]["jobs"]["F01"]["rejected"]
    policy.update(capacity="night_beds", reserve=2, checks=[])
    changed = prepare(s)
    assert "H2" in changed["network"]["jobs"]["F01"]["routes"]
    for o in s["objects"]:
        if o["type"] == "hub":
            assert changed["network"]["hubs"][o["id"]]["capacity"] == o["properties"]["night_beds"] - 2
    assert changed["summary"]["可用容量"] < base["summary"]["可用容量"]
    policy["reserve"] = 999
    with pytest.raises(ValueError, match="预留"):
        prepare(s)


@pytest.mark.parametrize("conditions,reason", [
    ({"closed_lanes": ["L11"]}, "中断"), ({"closed_hubs": ["H1"]}, "停用"),
    ({"budget": 0}, "预算"), ({"delay_minutes": 1440}, "时限"),
    ({"closed_lanes": ["H1"]}, "未发布"), ({"budget": True}, "整数"),
])
def test_lock_cannot_bypass_feasibility(conditions, reason):
    with pytest.raises(ValueError, match=reason):
        prepare(package(), locked_assignments={"F01": "H1"}, **conditions)


def test_cost_and_eligibility_are_recomputed_for_edits():
    s = package("bay-coldchain")
    contract = prepare(s, locked_assignments={"C01": "H1"})
    assert all(x["assignments"]["C01"] == "H1" for x in contract["mapping_choices"].values())
    for target, message in [("H2", "温度"), ("H3", "封闭")]:
        with pytest.raises(ValueError, match=message):
            offer(s, {"C01": target})
    with pytest.raises(ValueError, match="锁定"):
        offer(s, {}, locked_assignments={"C01": "H1"})
    s["scene"]["delivery"]["dispatch"]["checks"][0]["operator"] = "lte"
    assert "H2" in prepare(s)["network"]["jobs"]["C01"]["routes"]


def test_comparison_carries_only_public_data_and_real_votes():
    s = application()
    comparison = s["case_comparison"]
    assert "private" not in json.dumps(comparison)
    assert comparison["votes"] == {"domain_plan": 2, "metric_plan": 1}
    proof = s["verified_delivery"]
    assert comparison["plans"][0]["assignments"] == proof["candidate"]["assignments"]
    assert comparison["plans"][0]["assignment_ref"] == "P1"
    facts = evidence_for(s, request(s, comparison=True))
    assert "最终选择" in {x["title"] for x in facts}
    assert any("去向对照" in x["title"] for x in facts)


def test_walk_counts_and_awareness_of_actual_product_do_not_depend_on_first_chart():
    s = package("supply-rubber")
    axes = chart_axes(s)
    rows = axes["G1"]["rows"]
    assert len(rows) == 6 and sum(len(row["ids"]) for row in rows) == 42
    ids = {k for row in rows for k in row["ids"]}
    assert len(ids) == 38
    s["scene"]["delivery"]["experience"]["walks"].reverse()
    facts = evidence_for(s, request(s, assumptions={"price_change": 12, "cost_share": 30}))
    assert any("跨产品企业数 4" in f["detail"] for f in facts)
    assert "3.6" in facts[-1]["detail"]
    with pytest.raises(ValueError, match="起始产品"):
        evidence_for(s, request(s, subject=next(iter(ids))))


def test_architect_repairs_invalid_chart_choices_without_copying_values():
    snapshot = application()
    axes = chart_axes(snapshot)
    agent = {"id":"architect", "instructions":"选择互补的专题分析"}
    choices = [{k:c[k] for k in ("axis", "measure", "style", "sort")} for c in snapshot["analysis_charts"]]
    correct = {"design":"核对容量与去向", "interactions":["选择分组"], "charts":choices}
    prompts = []

    class Model:
        async def json(self, system, prompt, budget):
            prompts.append(json.loads(prompt))
            if len(prompts) == 1:
                raise ValueError("invalid model JSON")
            if len(prompts) == 2:
                return {**correct, "charts":[{**choices[0], "values":[999]}, choices[1]]}
            return correct

    proposal = asyncio.run(structured(Model(), agent, "architecture", {"goal":"分析"}, Design, axes=axes))
    assert proposal == correct and len(prompts) == 3
    assert prompts[0]["charts_required"] == 2
    assert all(set(row) == {"label","measures","categories"} for row in prompts[0]["chart_catalog"].values())
    assert all("validation_error" in p and "999" not in str(p) for p in prompts[1:])
    assert compile_charts(axes, proposal["charts"]) == snapshot["analysis_charts"]


def test_chart_input_cannot_choose_values_or_reuse_axis():
    s = application()
    axes = chart_axes(s)
    valid = [{k: c[k] for k in ("axis", "measure", "style", "sort")} for c in s["analysis_charts"]]
    assert compile_charts(axes, valid) == s["analysis_charts"]
    for mutation in ({"axis": "X"}, {"axis": "G2"}, {"measure": "injected"}, {"values": [9]},
                     {"style": "<script>"}, {"sort": "random"}):
        with pytest.raises(ValueError):
            compile_charts(axes, [{**valid[0], **mutation}, valid[1]])
    facts = evidence_for(s, request(s, chart={"axis": "G1", "row": 0}))
    assert any(f["title"].startswith("选中分组") for f in facts)
    with pytest.raises(ValueError):
        evidence_for(s, request(s, chart={"axis": "G1", "row": 59}))
    with pytest.raises(ValueError):
        evidence_for(s, request(s, chart={"axis": "G1", "row": 0}, comparison=True))


def request(s, **view):
    return Question(role=case_assistant.roles(s)[0]["id"], html_sha256="b" * 64, question="说明这次选择", view=view)


def test_read_only_question_context_replays_simulation_and_rejects_forged_result():
    s = application()
    before = deepcopy(s)
    simulation = {"budget": 0, "closed_hubs": ["H1"], "closed_lanes": [],
                  "assignments": {}, "delay_minutes": 5}
    facts = evidence_for(s, request(s, simulation=simulation))
    assert any("完成量 0" in row["detail"] and "待分配量 53" in row["detail"] for row in facts)
    assert any(row["title"] == "交付方案（对照）" for row in facts)
    with pytest.raises(ValueError):
        evidence_for(s, request(s, simulation={**simulation, "assignments": {"F01": "H1"}}))
    with pytest.raises(ValueError):
        evidence_for(s, request(s, selected="absent"))
    for extra in ({"url": "https://example.invalid"}, {"simulation": dict(simulation, cost=1000)},
                  {"simulation": dict(simulation, delay_minutes=True)}, {"comparison": "true"}):
        with pytest.raises(ValidationError):
            View(**extra)
    assert s == before


def test_named_condition_list_is_complete_and_cannot_be_replaced_by_partial_model_output():
    s = application()
    body = request(s)
    body.question = "哪些家庭需要无障碍通行？"
    table = {}
    facts = evidence_for(s, body, table)
    ids = [r["label"].split()[-1] for r in table["rows"]]
    expected = {o["properties"]["batch"] for o in s["objects"]
                if o["type"] == "job" and o["properties"]["accessible"]}
    assert set(ids) == expected and len(ids) == len(expected) == 6
    assert "F16" in ids and "6 个家庭" in table["summary"]
    source = next(f for f in facts if "按要求核对 · 需要无障碍通行" in f["title"])
    raw = {"reply":"应复核尚在等待的无障碍家庭及其可用去向。","evidence":[source["id"]]}
    assert case_assistant.answer_with_table(raw, facts, table)["table"] == table
    for text in ("共五户", "只有 F01", "仅 5 个家庭"):
        with pytest.raises(ValueError):
            case_assistant.answer_with_table({**raw, "reply":text}, facts, table)
    body.question = "哪些需要无障碍的家庭仍在等待？"
    table = {}
    evidence_for(s, body, table)
    assert {r["label"].split()[-1] for r in table["rows"]} == expected - set(s["verified_delivery"]["candidate"]["assignments"])
    for q in ["哪些人不需要无障碍通行？", "哪些家庭需要陪护区或需要无障碍通行？", "如何解释不同的优先级？"]:
        body.question, table = q, {}
        evidence_for(s, body, table)
        assert not table


def test_lists_follow_changed_data_and_published_labels_not_the_example_or_role():
    s = application()
    for o in s["objects"]:
        if o["type"] == "job":
            o["properties"]["accessible"] = False
    s["scene"]["delivery"]["dispatch"]["checks"][0]["name"] = "需要特殊设备"
    s["verified_delivery"]["network"] = prepare(s, delay_minutes=5)["network"]
    contract = prepare(s, delay_minutes=5)
    replacement = next(iter(contract["mapping_choices"].values()))["assignments"]
    s["verified_delivery"]["candidate"]["assignments"] = replacement
    table = {}
    body = request(s)
    body.question = "需要特殊设备的对象有哪些？"
    evidence_for(s, body, table)
    assert table["title"] == "需要特殊设备" and table["rows"] == [] and table["summary"].startswith("0 个")
    s = package("supply-rubber")
    table = {}
    body = request(s)
    body.question = "哪些企业跨多个产品经营？"
    evidence_for(s, body, table)
    assert table["summary"] == "4 家企业" and len(table["rows"]) == 4


def test_budget_and_reserve_ledger_is_recalculated_after_site_closure():
    snapshot = application()
    before = deepcopy(snapshot)
    simulation = {"budget": 0, "closed_hubs": ["H1"], "closed_lanes": [],
                  "assignments": {}, "delay_minutes": 5}
    body = request(snapshot, simulation=simulation)
    body.question = "预算还剩多少，哪些地方预留了床位？"
    table = {}
    facts = evidence_for(snapshot, body, table)
    assert table["kind"] == "balance" and table["summary"] == "剩余预算 0 元"
    rows = {row["label"]: row for row in table["rows"]}
    hubs = snapshot["verified_delivery"]["network"]["hubs"]
    assert rows[hubs["H1"]["name"]]["value"] == "停用"
    assert "预留 1" in rows[hubs["H2"]["name"]]["note"]
    assert rows[hubs["H2"]["name"]]["value"] == f'余量 {hubs["H2"]["capacity"]} 人'
    assert "0 个家庭" in table["rows"][-1]["value"]
    assert snapshot == before
    answer = {"reply":"账面余量需要结合匹配条件判断。", "evidence":[table["source"]]}
    assert case_assistant.answer_with_table(answer, facts, table)["table"] == table
    with pytest.raises(ValueError):
        case_assistant.answer_with_table({**answer, "reply":"预算还剩 1 元"}, facts, table)


def test_matching_fields_follow_operand_order_and_published_names():
    s = package("bay-coldchain")
    policy = s["scene"]["delivery"]["dispatch"]
    _, conditions = case_assistant._matching_terms(s, policy)
    assert "最高允许温度（℃） ≥ 库温（℃）" in conditions.values()
    assert any("需要封闭月台" in text and "必须为真" in text for text in conditions.values())
    policy["checks"][0]["operator"] = "lte"
    _, conditions = case_assistant._matching_terms(s, policy)
    assert "最高允许温度（℃） ≤ 库温（℃）" in conditions.values()
    contract = prepare(s)
    s["verified_delivery"] = {
        "candidate": next(iter(contract["mapping_choices"].values())),
        "network": contract["network"], "inputs": {},
        "function": {"code": "dispatch", "revision": sha256(SOURCE.read_bytes()).hexdigest()},
    }
    body = request(s)
    body.question = "预算有多少余额？"
    table = {}
    facts = evidence_for(s, body, table)
    assert any("最高允许温度（℃）" in row["detail"] and "≤" in row["detail"] for row in facts)
    assert any("预留 2" in row["note"] and "托" in row["value"] for row in table["rows"])


def test_answer_references_known_rows_without_inventing_quantities():
    facts = [{"id": "E1", "title": "库温", "detail": "-18 ℃"}, {"id": "E2", "title": "账目", "detail": "1250 元"}]
    assert ground_answer({"reply": "预算 1,250 元", "evidence": ["E2", "E2"]}, facts)["evidence"] == facts[1:]
    for claim, refs in [("预算 1250 元", ["E1"]), ("温度 18 ℃", ["E1"]), ("无", ["E3"])]:
        with pytest.raises(ValueError):
            ground_answer({"reply": claim, "evidence": refs}, facts)


def release_fixture(tmp_path, monkeypatch):
    s = application()
    scene = s["scene"]["id"]
    folder = tmp_path / "cases" / scene / "run-abc"
    folder.mkdir(parents=True)
    src = io.BytesIO()
    with zipfile.ZipFile(src, "w") as z:
        z.writestr("data/snapshot.json", json.dumps(s))
    files = {"index.html": b"verified-app", "source.zip": src.getvalue()}
    manifest = {"status": "completed", "scene_id": scene, "scene_revision": "published", "run_id": "run-abc",
                "files": {name: sha256(content).hexdigest() for name, content in files.items()}}
    (folder / "run-manifest.json").write_text(json.dumps(manifest))
    for name, data in files.items():
        (folder / name).write_bytes(data)
    monkeypatch.setattr(settings, "EVIDENCE", tmp_path / "cases")
    return s, folder, manifest["files"]["index.html"]


def test_only_verified_application_source_can_reach_questions(tmp_path, monkeypatch):
    s, folder, digest = release_fixture(tmp_path, monkeypatch)
    args = (None, "release", "river-relief", "run-abc")
    assert read_application(*args) == (s, digest)
    with pytest.raises(MissingCase):
        read_application(None, "release", "..", "run-abc")
    with pytest.raises(MissingCase):
        read_application(None, "release", "river-relief", "absent")
    (folder / "source.zip").write_bytes(b"changed")
    with pytest.raises(InvalidCase):
        read_application(*args)


def test_http_questions_are_bound_to_product_role_and_server_model(tmp_path, monkeypatch):
    s, folder, digest = release_fixture(tmp_path, monkeypatch)
    requests = []

    class Profiles:
        def default_ref(self):
            return {"id": "server", "version": 7, "model_name": "local", "api_key": "test-private-marker"}

        def resolve(self, key, version):
            assert (key, version) == ("server", 7)
            return self.default_ref()

    class Gateway:
        def __init__(self, profile, probe):
            assert profile["id"] == "server" and probe is True

        def __enter__(self): return self
        def __exit__(self, *args): pass

        async def json(self, system, text, budget):
            requests.append(json.loads(text))
            if len(requests) == 1:
                return {"reply": "无效引用", "evidence": ["Z9"]}
            return {"reply": "见演练来源说明。", "evidence": ["E1"]}

    monkeypatch.setattr(case_assistant, "ModelGateway", Gateway)
    app = FastAPI()
    app.include_router(case_assistant.application_routes(None, Profiles()))
    client = TestClient(app)
    base = "/api/agent/applications/release/river-relief/run-abc"
    info = client.get(base + "/context")
    assert info.status_code == 200 and "test-private-marker" not in info.text
    assert info.json()["object_names"]["H1"] == s["verified_delivery"]["network"]["hubs"]["H1"]["name"]
    chart = s["analysis_charts"][0]
    assert info.json()["chart_labels"][chart["axis"]][0] == chart["rows"][0]["label"]
    assert "properties" not in info.json()["object_names"]
    body = {**request(s).model_dump(), "html_sha256": digest}
    for extra, code in [({"role": "outside"}, 422), ({"html_sha256": "0"*64}, 409), ({"model": "fake"}, 422)]:
        assert client.post(base + "/questions", json={**body, **extra}).status_code == code
    assert not requests
    answer = client.post(base + "/questions", json=body)
    assert answer.status_code == 200 and answer.json()["model_version"] == 7
    assert len(requests) == 2 and "correction" in requests[1]
    assert "test-private-marker" not in str(requests) + answer.text
    assert answer.json()["evidence"][0] == requests[1]["facts"][0]
    (folder / "index.html").write_text("changed")
    assert client.post(base + "/questions", json=body).status_code == 409
    assert len(requests) == 2
