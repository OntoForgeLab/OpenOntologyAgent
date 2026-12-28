"""Exercise publication boundaries with mutable drafts and immutable snapshots."""
from copy import deepcopy
import json
from pathlib import Path

import pytest

from ontology import metrics
from ontology.catalog import connect
from ontology.publications import Problem

ROOT = Path(__file__).resolve().parents[2]
SCENE = "river-relief"


def test_visibility_and_repeated_paths(catalog):
    snap = catalog.snapshot("case-a")
    snap["objects"][1]["visibility"] = ["auditor"]
    snap["links"].append(dict(snap["links"][0], id="second-path"))
    snap["scene"]["revision"] = "restricted"
    with catalog.db:
        catalog.record(snap)
    for actor, total, count in (("auditor", 7, 2), ("visitor", 5, 1), ("admin", 7, 2)):
        seen = catalog.snapshot("case-a", role=actor)
        assert len(seen["objects"]) == 1 + count
        if actor == "visitor":
            assert all(l["target"] != "record-a-1" for l in seen["links"])
        q = metrics.query(seen, "measure-a", group="group-a")
        assert (q["value"], q["sample_count"]) == (total, count)


@pytest.mark.parametrize("kind,expected", [("sum", 7), ("avg", 3.5), ("count", 2)])
def test_compiled_sql_and_scoped_aggregate(catalog, kind, expected):
    snap = catalog.snapshot("case-a")
    snap["metrics"][0]["kind"] = kind
    command = str(ROOT / "ontology/semantic-runtime/run.sh")
    q = metrics.query(snap, "measure-a", command, group="group-a")
    assert q == dict(metrics.query(snap, "measure-a", group="group-a"), engine="cube")
    assert q["value"] == expected and len(q["object_refs"]) == 2
    assert metrics.query(snap, "measure-a", command, filters={"quantity": 0})["value"] == 0
    with pytest.raises(Problem):
        metrics.query(snap, "measure-a", group="record-a-1")


def test_filters_cannot_override_published_constraints(catalog):
    snap = catalog.snapshot("case-a")
    snap["metrics"][0]["filters"] = {"quantity": 2}
    assert metrics.query(snap, "measure-a")["value"] == 2
    for bad in [{"quantity": 5}, {"absent": "foo"}]:
        with pytest.raises(Problem):
            metrics.query(snap, "measure-a", filters=bad)


def test_rules_sources_and_revisions(catalog):
    scene = catalog.scene("case-b")
    derived = catalog.save(dict(id="custom", name="复核", template_id=scene["template_id"],
                                data_snapshot=scene["data_snapshot"], business_rules_source="template"))
    assert derived["business_rules"] == catalog.describe(derived["template_id"], derived["template_revision"])["business_rules"]
    first = catalog.publish("custom")["revision"]
    catalog.save(dict(derived, business_rules="按组复核"), "custom")
    assert catalog.snapshot("custom")["scene"]["business_rules"] == derived["business_rules"]
    second = catalog.publish("custom")["revision"]
    assert first != second
    catalog.save(dict(catalog.scene("custom"), business_rules=""), "custom")
    catalog.publish("custom")
    assert catalog.snapshot("custom")["scene"]["business_rules"] == ""
    assert catalog.snapshot("custom", second)["scene"]["business_rules"] == "按组复核"


def test_template_and_child_survive_restart(catalog, tmp_path):
    origin = catalog.scene("case-a")
    child = catalog.save(dict(id="copy", name="复核", template_id=origin["template_id"], data_snapshot="dataset-a"))
    rev = catalog.publish(child["id"])["revision"]
    frozen = catalog.snapshot("copy", rev)
    catalog.save(dict(origin, name="用户草稿"), "case-a")
    doc = json.loads(Path(__file__).with_name("catalog.json").read_bytes())
    doc["domain_definitions"][0]["name"] = "更新后的模板"
    source = tmp_path / "catalog.json"
    source.write_text(json.dumps(doc))
    with connect(tmp_path / "workbench.db") as fresh:
        fresh.initialize(source)
        assert fresh.scene("case-a")["name"] == "用户草稿"
        assert fresh.snapshot("copy") == frozen
        assert fresh.describe(child["template_id"], child["template_revision"])["name"] != "更新后的模板"
        assert "更新后的模板" in {t["name"] for t in fresh.templates()}


def test_idempotent_action_pins_revision(catalog):
    args = ("case-a", "register_evidence_review", "check-1")
    props = dict(object_id="record-a-1", conclusion="数量已核实", source_ref="订单")
    first = catalog.review(*args, props, "admin")
    catalog.save(dict(catalog.scene("case-a"), name="下一版"), "case-a")
    revision = catalog.publish("case-a")["revision"]
    assert first == catalog.review(*args, props, "admin")
    assert not catalog.reviews("case-a", revision)
    with pytest.raises(Problem) as err:
        catalog.review(*args, dict(props, conclusion="不同结论"), "admin")
    assert err.value.status == 409


def test_preview_and_optimistic_import(store, packages):
    pkg = packages["workspace"]
    sid = pkg["scene"]["id"]
    assert store.import_package(pkg, preview=True)["effect"] == "create"
    assert not store.latest(sid)
    old = store.import_package(pkg)
    copy = dict(format_version=1, **store.snapshot(sid))
    assert store.import_package(copy, preview=True)["effect"] == "unchanged"
    pkg["scene"]["delivery"]["workspace"]["title"] = "分组视图"
    assert "应用交互与验收" in store.import_package(pkg, preview=True)["changes"]
    with pytest.raises(Problem):
        store.import_package(pkg)
    new = store.import_package(pkg, old["revision"])
    assert new["revision"] != old["revision"]
    assert store.import_package(copy, preview=True)["effect"] == "historical"
    store.save(dict(new, name="草稿"), sid)
    pkg["scene"]["name"] = "另一版"
    assert store.import_package(pkg, preview=True)["effect"] == "draft"
    with pytest.raises(Problem):
        store.import_package(pkg, new["revision"])
    assert store.snapshot(sid, old["revision"])["scene"] == old


def test_upgrade_requires_known_revision_and_unedited_draft(store, packages, tmp_path):
    folder = tmp_path / "seeds"
    folder.mkdir()
    pkg = packages["workspace"]
    first = store.import_package(pkg)
    sid = first["id"]
    pkg["scene"]["name"] = "更新版"

    def reseed(rev):
        (folder / "sample.json").write_text(json.dumps(dict(pkg, upgrade_from=[rev])))
        store.initialize(folder)

    reseed("unknown")
    assert store.latest(sid) == first["revision"]
    reseed(first["revision"])
    assert store.latest(sid) != first["revision"]
    store.save(dict(store.scene(sid), name="编辑中"), sid)
    pkg["scene"]["name"] = "再次更新"
    reseed(store.latest(sid))
    assert store.scene(sid)["name"] == "编辑中"
    assert store.snapshot(sid)["scene"]["name"] == "更新版"


@pytest.mark.parametrize("key,value", [
    ("object_type", "missing"), ("totals", ["branch"]), ("columns", ["branch", "branch"]),
    ("group_by", "queue"), ("cases", None), ("minimum_field", "category"),
    ("case.filters", {"branch": "unknown"}), ("case.expected_ids", ["missing"]),
    ("case.expected_totals", {"missing": 1}), ("case.javascript", "invalid"),
])
def test_reject_invalid_workspace(store, packages, key, value):
    pkg = packages["workspace"]
    workspace = pkg["scene"]["delivery"]["workspace"]
    target = workspace["cases"][0] if key.startswith("case.") else workspace
    target[key.split(".")[-1]] = value
    with pytest.raises(ValueError):
        store.import_package(pkg, preview=True)


def test_dispatch_versions_and_recomputation(store):
    original = store.snapshot(SCENE)
    pkg = deepcopy(dict(format_version=1, **original))
    rev = original["scene"]["revision"]
    pkg["scene"]["delivery"]["dispatch"].update(capacity="night_beds", reserve=2)
    pkg["scene"]["delivery"]["experience"]["roles"][0]["name"] = "夜间复核"
    new = store.import_package(pkg, rev)

    def capacity(version):
        out = store.functions.run(SCENE, version, "admin", {"operation": "prepare"})
        return out["result"]["summary"]["可用容量"]

    assert capacity(rev) == 43 and capacity(new["revision"]) < capacity(rev)
    assert original == store.snapshot(SCENE, rev)


@pytest.mark.parametrize("keys,value", [
    (("dispatch", "reserve"), -1), (("dispatch", "capacity"), "unknown"),
    (("dispatch", "checks", 0, "operator"), "expression"),
    (("experience", "water"), [[999, 180]]), (("experience", "roles", 0, "questions"), []),
    (("experience", "walks"), [dict(name="逆向", start="job", path=["^starts"])]),
    (("discussion", "domain_focus"), "固定选择"), (("validation", "function", "revision"), "missing"),
])
def test_reject_invalid_dispatch_settings(store, keys, value):
    pkg = dict(format_version=1, **store.snapshot(SCENE))
    obj = pkg["scene"]["delivery"]
    for key in keys[:-1]:
        obj = obj[key]
    obj[keys[-1]] = value
    with pytest.raises(ValueError):
        store.import_package(pkg, preview=True)


def test_published_data_versions_survive_restart(store, tmp_path):
    assert len(store.datasets()) == 6 and len(store.templates()) == len(store.models()) == 5
    for scene in store.scenes():
        exported = dict(format_version=1, **store.snapshot(scene["id"]))
        assert store.import_package(exported)["revision"] == scene["revision"]
    snapshot = store.snapshot("flood-shelter")
    first = snapshot["scene"]["revision"]
    next(row for row in snapshot["objects"] if row["type"] == "shelter")["properties"]["capacity"] = 0
    new = store.import_package(dict(format_version=1, **snapshot), first)
    assert new["revision"] != first
    empty = tmp_path / "empty"
    empty.mkdir()
    with connect(tmp_path / "workbench.db") as reloaded:
        reloaded.initialize(empty)
        assert len(reloaded.datasets()) == 7
        seed = json.loads((ROOT / "data/scene-packages/flood-shelter.json").read_bytes())
        assert reloaded.import_package(seed, preview=True)["revision"] == first
        assert reloaded.latest("flood-shelter") == new["revision"]
        child = reloaded.save(dict(id="relocation", name="异地安置", data_snapshot=new["data_snapshot"],
                                   template_id=new["template_id"]))
        assert child["delivery"] == new["delivery"]
        second = reloaded.publish("relocation")
        pkg = dict(format_version=1, **reloaded.snapshot("relocation"))
        assert reloaded.import_package(pkg)["revision"] == second["revision"]


def test_legacy_snapshot_preserves_a_dataset_bound_template(catalog):
    snap = catalog.snapshot("case-a")
    template = snap["scene"]["template_id"]
    version = "dataset-bound"
    with catalog.db:
        catalog.save_template(dict(id=template, revision=version, base=snap), False)
    child = catalog.save(dict(id="pinned", name="数据绑定场景", template_id=template, template_revision=version))
    assert child["data_snapshot"] == snap["scene"]["data_snapshot"]
    catalog.publish(child["id"])
    assert len(catalog.snapshot(child["id"])["objects"]) == len(snap["objects"])
    with pytest.raises(Problem):
        catalog.save(dict(child, data_snapshot="dataset-b"), child["id"])


def test_walk_must_follow_both_endpoints(store):
    pkg = dict(format_version=1, **store.snapshot(SCENE))
    cfg = pkg["scene"]["delivery"]["experience"]
    links = {r["id"]: r for model in pkg["models"] for r in model["links"]}
    rel = links["starts"]
    cfg["walks"] = [dict(name="来回查找", start=rel["source"], path=["starts", "^starts"])]
    assert store.import_package(pkg, preview=True)["effect"] == "update"
    cfg["walks"][0]["path"] = ["starts", "starts"]
    with pytest.raises(Problem):
        store.import_package(pkg, preview=True)
