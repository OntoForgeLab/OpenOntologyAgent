"""Pinned function versions, trial preconditions and agreement with mandatory validation."""
import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from ontology.api import create_app
from ontology.contracts import FunctionDraft
from ontology.execution import BUILTINS, evaluate, interpret, ref, required_base, validate_dependencies
from ontology.publications import Problem, decode


ROOT = Path(__file__).resolve().parents[2]
FLOOD = "flood-shelter"
LIMIT = """def limit_check(snapshot: dict, arguments: dict) -> dict:
    limit = arguments.get('household_limit', 7)
    if arguments['operation'] == 'prepare':
        return {'result': {'facts': {'本次户数上限': limit}, 'instructions': '入住户数不可超过本次户数上限。'}}
    assigned = arguments['proposal'].get('assignments', {})
    if len(assigned) > limit:
        raise ValueError('超出本次户数上限')
    return {'result': {'实际入住户数': len(assigned)}}
"""


@pytest.fixture
def api(tmp_path):
    with TestClient(create_app(tmp_path / "workbench.db", ROOT / "data/scene-packages")) as client:
        yield client


def spec(**changes):
    data = dict(scene_id=FLOOD, name="安置上限", description="A < B & C", content=LIMIT,
                input_fields=[dict(code="household_limit", type="integer", label="本次户数上限")])
    return decode(FunctionDraft, {**data, **changes})


def test_lifecycle_and_mandatory_base(api):
    path = "/api/ontology/functions/limit_check/"
    scene = api.get(f"/api/ontology/scenes/{FLOOD}").json()["data"]
    revision = scene["revision"]
    draft = api.put(path + "draft", json=spec()).json()["data"]
    assert draft["version"] == 1 and len(draft["input_fields"]) == 4
    assert draft["base_function"] == scene["delivery"]["validation"]["function"]
    assert api.put(path + "draft", json=spec()).status_code == 409

    def publish():
        return api.post(path + "publish", json={"version": 1})

    def trial(limit, plan=None):
        args = dict(household_limit=limit, operation="prepare", closed_site_ids=["s1"])
        if plan is not None:
            args.update(operation="validate", proposal={"assignments": plan})
        return api.post(path + "trial", json=dict(version=1, scene_revision=revision, arguments=args))

    plan = dict(h1="s2", h2="s2", h4="s3", h7="s3")
    assert trial(3, plan).status_code == publish().status_code == 409
    facts = trial(3).json()["data"]["result"]
    assert facts["facts"]["本次户数上限"] == 3 and facts["summary"]["gap"] == 2
    assert trial(3, plan).json()["data"]["violation"] == "超出本次户数上限"
    assert trial(7, plan).status_code == publish().status_code == 409
    assert trial(7).status_code == 200
    assert "无法入住" in trial(7, dict(plan, h1="s1")).json()["data"]["violation"]
    good = trial(7, plan).json()["data"]["result"]
    assert good["served"] == 15 and good["实际入住户数"] == 4
    assert publish().json()["data"]["status"] == "published"
    assert api.get("/api/ontology/functions/drafts").json()["data"] == []
    scene["delivery"]["validation"]["function"] = ref(draft)
    assert api.put(f"/api/ontology/scenes/{FLOOD}", json=scene).status_code == 200
    new = api.post(f"/api/ontology/scenes/{FLOOD}/publish").json()["data"]
    for ver, expected in ((revision, draft["base_function"]), (new["revision"], ref(draft))):
        reply = api.post("/mcp", json=dict(jsonrpc="2.0", id="1", method="tools/call", params=dict(
            name="ontology_run_function", arguments=dict(scene_id=FLOOD, revision=ver, arguments=dict(operation="prepare")))))
        assert json.loads(reply.json()["result"]["content"][0]["text"])["function"] == expected


@pytest.mark.parametrize("headers,body,status", [
    ({"Sec-Fetch-Site": "cross-site"}, "{}", 403), ({"Origin": "https://elsewhere.invalid"}, "{}", 403),
    ({"Content-Type": "text/plain"}, "{}", 415), ({}, "{} {}", 400), ({}, '{"origin":"registry"}', 400),
    ({}, json.dumps(dict(content="a" * (520 << 10))), 400),
])
def test_invalid_editor_request(api, headers, body, status):
    response = api.put("/api/ontology/functions/bad/draft", content=body,
                       headers={"Content-Type": "application/json", **headers})
    assert response.status_code == status


def test_drafts_and_trial_evidence_are_versioned(store):
    fn = store.functions
    draft = fn.save("limit_check", spec())
    rev = store.latest(FLOOD)
    _, before = fn.working("limit_check", 1)
    trial = dict(version=1, scene_revision=rev, arguments={"operation": "prepare"})
    fn.trial("limit_check", trial)
    with pytest.raises(Problem):
        fn.write(draft, before, rev)
    with pytest.raises(Problem):
        fn.save("limit_check", spec(version=1, scene_id="supply-rubber"))
    store.save(dict(store.scene(FLOOD), name="更新版本"), FLOOD)
    store.publish(FLOOD)
    with pytest.raises(Problem):
        fn.trial("limit_check", trial)
    invalid = fn.save("limit_check", spec(version=1, content="def invalid("))
    assert invalid["version"] == 2
    with pytest.raises(Problem):
        fn.trial("limit_check", dict(trial, version=2, scene_revision=store.latest(FLOOD)))


@pytest.mark.parametrize("field", [
    dict(code="operation", type="string"), dict(code="closed_site_ids", type="string"),
    dict(code="chosen", type="object", object_type="absent"), dict(code="hidden", type="integer", hidden=True),
])
def test_reserved_inputs(store, field):
    with pytest.raises(Problem):
        store.functions.save("limit_check", spec(input_fields=[dict(field, label="测试")]))


def test_standalone_rule(store, packages):
    s = store.import_package(packages["workspace"])
    snap = store.snapshot(s["id"])
    code = """def check_row(snapshot: dict, arguments: dict) -> dict:
    if arguments['operation'] == 'prepare':
        return {'result': {'facts': {'条数': len(snapshot['objects'])}, 'instructions': '检查条目'}}
    if not arguments['proposal'].get('title'):
        raise ValueError('需要标题')
    return {'result': {'已核对': True}}
"""
    fn = store.functions
    fn.save("check_row", spec(scene_id=s["id"], content=code, input_fields=[
        dict(code="chosen", type="object", object_type="holding", required=True, label="条目")]))
    selected = next(o["id"] for o in snap["objects"] if o["type"] == "holding")

    def trial(key, validate=False):
        args = dict(operation="prepare", chosen=key)
        if validate:
            args.update(operation="validate", proposal={"title": "清单"})
        return fn.trial("check_row", dict(version=1, scene_revision=s["revision"], arguments=args))

    with pytest.raises(Problem):
        trial("missing")
    assert trial(selected)["result"]["facts"]["条数"] == len(snap["objects"])
    assert trial(selected, True)["result"]["已核对"]
    trial(selected)
    with pytest.raises(Problem):
        fn.publish("check_row", 1)
    trial(selected, True)
    assert fn.publish("check_row", 1)["status"] == "published"


def rule(body):
    return dict(code="check_route", content="def check_route(snapshot: dict, arguments: dict) -> dict:\n    " +
                body.replace("\n", "\n    "))


@pytest.mark.parametrize("expr", ["import os", "while True: pass", "open('x')", "snapshot.__class__",
                                  "getattr({}, 'name')", "arguments['x'] = 1", "def nested(): pass",
                                  "f'{1:9d}'", "lambda: 1", "return {} ** {}"])
def test_interpreter_enforces_subset_in_all_branches(expr):
    with pytest.raises(Problem):
        interpret(rule(f"if False:\n    {expr}\nreturn {{'result': {{}}}}"))


@pytest.mark.parametrize("body", [
    "return {'violation': 'fake'}", "return {'result': []}", "return {'result': {'n': 1 / 0}}",
    "return {'result': {'n': 'a' * 1000000000}}", "x = []\nx.append(x)\nreturn {'result': {'x': x}}",
    "for a in arguments['rows']:\n    for b in arguments['rows']:\n        val = b + a\nreturn {'result': {}}",
])
def test_output_and_budget_constraints(body):
    with pytest.raises(Problem):
        interpret(rule(body), {"objects": []}, {"rows": list(range(400))})


def test_mandatory_binding_survives_solo_and_closed_sites(store):
    pkg = dict(format_version=1, **store.snapshot(FLOOD))
    old = pkg["scene"]["revision"]
    delivery = pkg["scene"]["delivery"]
    del delivery["discussion"]
    solo = store.import_package(pkg, old)

    def call(**args):
        return store.functions.run(FLOOD, solo["revision"], "public", args)

    summary = call(operation="prepare", closed_site_id="s1", closed_site_ids=["s2", "s1"])["result"]["summary"]
    assert summary["gap"] == 9 and len(summary["closed_ids"]) == 2
    args = dict(summary["carry_forward"], operation="validate", proposal={"assignments": {"h1": "s2"}})
    assert call(**args)["violation"]
    args["proposal"]["assignments"] = dict(h4="s3", h7="s3")
    assert call(**args)["result"]["served"] == 8
    assert call(**dict(args, locked_assignments={"h5": "s3"}))["violation"]
    del delivery["validation"]
    with pytest.raises(Problem):
        store.import_package(pkg, preview=True)
    assert "discussion" in store.snapshot(FLOOD, old)["scene"]["delivery"]


def test_transfer_uses_constraints_from_the_scene(store, packages):
    s = store.import_package(packages["transfer"])
    snap = store.snapshot(s["id"])
    assert store.import_package(dict(format_version=1, **snap), preview=True)["revision"] == s["revision"]
    fn = store.functions.bound(s)
    assert evaluate(fn, snap, dict(operation="prepare"))["result"]["snapshot_key"] == "transfer_decision"
    for site, cost, days in (("west", 10, 15), ("south", 4, 6)):
        args = dict(operation="validate", proposal={"assignments": {"copy1": site, "copy2": "south"}})
        checked = evaluate(fn, snap, args)["result"]["verified"]
        assert (checked["调拨成本（元）"], checked["减少等待（人天）"], checked["尚待满足预约"]) == (cost, days, 1)
    assert evaluate(fn, snap, dict(operation="validate", proposal={"assignments": {"copy1": "west", "copy2": "west"}}))["violation"]


def test_supplier_identity_instead_of_count(store):
    args = dict(operation="validate", proposal={"candidate_ids": ["repeated"] * 38})
    assert store.functions.run("supply-rubber", store.latest("supply-rubber"), "public", args)["violation"]


def test_previous_checkers_and_protected_base(store):
    snap = store.snapshot(FLOOD)
    base = store.functions.bound(snap["scene"])
    archived = [fn for fn in BUILTINS.values() if fn["code"] == base["code"] and fn["origin"] == "archive"]
    assert archived and all(evaluate(fn, snap, dict(operation="prepare"))["result"] for fn in archived)
    ext = dict(origin="user", capability=base["capability"])
    with pytest.raises(Problem):
        validate_dependencies(ext, snap)
    with pytest.raises(Problem):
        required_base(dict(ext, base_function=dict(ref(base), code="downstream")))


def test_mandatory_feasibility_and_user_limit(store):
    snap = store.snapshot(FLOOD)
    fn = store.functions.save("limit_check", spec())
    def check(limit, plan):
        return evaluate(fn, snap, dict(operation="validate", closed_site_ids=["s1"],
                                      household_limit=limit, proposal=dict(assignments=plan)))
    three = dict(h1="s2", h2="s2", h4="s3")
    assert check(3, three)["result"]["实际入住户数"] == 3
    assert "闲置" in check(4, three)["violation"]
    assert "上限" in check(2, three)["violation"]
    assert "无法入住" in check(3, dict(three, h1="s1"))["violation"]
    assert "超出容量" in check(3, dict(three, h4="s2"))["violation"]


@pytest.mark.parametrize("code,prior", [
    ("allocation", "782756bf0326cf622063fff8730a70f2b3bbad4a36345f7ac7a6fdd91a9dd059"),
    ("transfer", "f5a4d852faf2d89833572f2d14a794a1db8b6437f1cc9b94bbebf0ad8f6b4840"),
])
def test_upgrade_keeps_prior_checker_and_rejects_injected_parameters(store, packages, code, prior):
    pkg = packages["transfer"] if code == "transfer" else json.loads(
        (ROOT / "data/scene-packages/flood-shelter.json").read_bytes())
    pkg["scene"]["delivery"]["validation"]["function"]["revision"] = prior
    before = store.import_package(pkg, preview=True)
    sid, rev = before["scene"]["id"], before["revision"]
    assert rev in pkg["upgrade_from"] and BUILTINS[code, prior]["origin"] == "archive"
    if code == "transfer":
        store.import_package(pkg)
    else:
        assert store.latest(sid) != rev
    fn = BUILTINS[code, prior]
    with pytest.raises(Problem):
        evaluate(fn, store.snapshot(sid), {"operation": "prepare", "_can_add": True})


def test_concurrent_writes_share_one_expected_version(store, tmp_path):
    from concurrent.futures import ThreadPoolExecutor
    from ontology.catalog import connect

    store.functions.save("limit_check", spec())

    def edit(name):
        with connect(tmp_path / "workbench.db") as db:
            try:
                return db.functions.save("limit_check", spec(version=1, name=name))["version"]
            except Problem as exc:
                return exc.status

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sorted(pool.map(edit, ["草稿一", "草稿二"])) == [2, 409]
