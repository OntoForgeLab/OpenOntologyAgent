"""Public ontology HTTP and MCP contracts against fixed scenario expectations."""
from hashlib import sha256
import json
from pathlib import Path

import pytest

from checks import EXPECTED, data, rpc, tool
from stack import ROOT, SCENES


def fingerprint(rows):
    canonical = json.dumps(sorted(rows, key=lambda row: row["id"]), ensure_ascii=False,
                           sort_keys=True, separators=(",", ":"))
    return sha256(canonical.encode()).hexdigest()


def test_health_routes_and_mcp(lab):
    assert lab.onto.get("/health").json()["data"]["status"] == "ok"
    assert lab.api.get("/health").status_code == 200
    paths = lab.api.get("/openapi.json").raise_for_status().json()["paths"]
    registered = {method.upper() + " " + path for path, verbs in paths.items() for method in verbs}
    assert registered == set(Path(__file__).with_name("agent_routes.txt").read_text().splitlines())
    version = "2025-06-18"
    result = rpc(lab.onto, "initialize", protocolVersion=version, capabilities={},
                 clientInfo={"name": "regression", "version": "1"})
    assert result["protocolVersion"] == version
    assert lab.onto.post("/mcp", json={"jsonrpc": "2.0", "method": "notifications/initialized"}).status_code == 202
    assert {t["name"] for t in rpc(lab.onto, "tools/list")["tools"]} == {
        "ontology_get_snapshot", "ontology_query_objects", "ontology_get_related",
        "ontology_query_metrics", "ontology_run_function", "ontology_apply_action"}


@pytest.mark.parametrize("scene", SCENES)
def test_snapshot_contract(lab, scene):
    client = lab.onto
    expected = EXPECTED[scene]
    rev = expected["revision"]
    prefix = "scenes/" + scene
    assert scene in {s["id"] for s in data(client, "scenes")}
    current = data(client, prefix)
    assert current["revision"] == rev
    assert current["delivery"]["validation"]["function"] == expected["function"]
    query = {"scene_id": scene, "revision": rev}
    snap = data(client, prefix + "/snapshot", params={"revision": rev, "for_run": "true"})
    assert snap["scene"]["revision"] == rev
    assert snap == tool(client, "ontology_get_snapshot", **query)
    assert len(snap["objects"]) == expected["objects"]
    assert len(snap["links"]) == expected["links"]
    assert fingerprint(snap["objects"]) == expected["object_digest"]
    assert fingerprint(snap["links"]) == expected["link_digest"]
    assert current["data_snapshot"] == expected["data_snapshot"]
    assert current["data_snapshot"] in {d["id"] for d in data(client, "datasets")}
    dataset = data(client, "datasets/" + current["data_snapshot"])
    # The dataset endpoint serves a definition, only the snapshot includes rows.
    assert dataset["scene"]["data_snapshot"] == current["data_snapshot"]
    assert not dataset["objects"] and not dataset["links"]
    assert {m["id"] for m in dataset["models"]} == set(current["model_ids"])
    template = current["template_id"]
    assert template in {t["id"] for t in data(client, "domain-templates")}
    source = data(client, f"domain-templates/{template}/versions/{current['template_revision']}")
    assert source["revision"] == current["template_revision"]
    assert set(current["model_ids"]) <= {m["id"] for m in data(client, "models")}
    assert {m["id"] for m in data(client, "metrics", params=query)} == set(expected["metrics"])
    assert set(snap["metric_results"]) == set(expected["metrics"])
    for key, value in expected["metrics"].items():
        measured = data(client, prefix + "/metrics/query", "POST", json={"metric_id": key, "revision": rev})
        assert measured == snap["metric_results"][key] == tool(client, "ontology_query_metrics", **query, metric_id=key)
        assert (measured["value"], measured["engine"], measured["model_revision"]) == (value, "cube", rev)
        assert measured["data_snapshot"] == expected["data_snapshot"]
    target = expected["target"]
    kind = next(row["type"] for row in snap["objects"] if row["id"] == target)
    rows = data(client, "objects", params=dict(query, type=kind))
    assert rows == tool(client, "ontology_query_objects", **query, type=kind)
    assert {row["id"] for row in rows} == {row["id"] for row in snap["objects"] if row["type"] == kind}
    linked = data(client, "related", params=dict(query, object_id=target))
    assert linked == tool(client, "ontology_get_related", **query, object_id=target)
    assert sorted(row["id"] for row in linked["objects"]) == expected["related"]
    assert linked["links"] and all(target in (row["source"], row["target"]) for row in linked["links"])
    prepared = tool(client, "ontology_run_function", **query, arguments={"operation": "prepare"})
    assert prepared["function"] == expected["function"] and prepared["result"]
    missing = client.get("/api/ontology/" + prefix + "/snapshot", params={"revision": "missing"})
    assert missing.status_code == 404 and missing.json()["error"]
    assert rpc(client, "tools/call", name="ontology_query_metrics",
               arguments=dict(query, metric_id="missing"))["isError"]


def test_import_export_and_versions(lab):
    client = lab.onto
    model = json.loads((ROOT / "data/domain-models/delta-relief.json").read_bytes())
    for op in ("preview", "import"):
        assert data(client, "domain-models/" + op, "POST", json=model)["id"] == model["id"]
    package = json.loads((ROOT / "data/scene-packages/river-relief.json").read_bytes())
    preview = data(client, "scene-packages/preview", "POST", json=package)
    assert preview["effect"] == "unchanged"
    current = data(client, "scene-packages/import", "POST",
                   params={"base_revision": preview["current_revision"]}, json=package)
    assert current["revision"] == EXPECTED["river-relief"]["revision"]
    exported = client.get("/api/ontology/scenes/river-relief/package").raise_for_status()
    assert "river-relief.json" in exported.headers["content-disposition"]
    assert exported.json()["models"] and exported.json()["scene"]["id"] == "river-relief"
    assert data(client, "scene-packages/preview", "POST", json=exported.json())["effect"] == "unchanged"


def test_scene_publication_and_review(lab):
    client = lab.onto
    name = "regression-river"
    route = "scenes/" + name
    draft = dict(data(client, "scenes/river-relief"), id=name, name="回归演练", revision="")
    created = data(client, "scenes", "POST", status=201, json=draft)
    assert client.post("/api/ontology/scenes", json=draft).status_code == 409
    rev1 = data(client, route + "/publish", "POST")["revision"]
    updated = dict(created, name="回归演练第二版", revision=rev1)
    data(client, route, "PUT", json=updated)
    rev2 = data(client, route + "/publish", "POST")["revision"]
    assert rev2 != rev1
    assert data(client, route + "/snapshot")["scene"]["name"] == updated["name"]
    assert data(client, route + "/snapshot", params={"revision": rev1})["scene"]["name"] == draft["name"]
    action = "register_evidence_review"
    properties = {"object_id": "F13", "conclusion": "核对整户去向", "source_ref": "notes", "revision": rev1}
    body = {"command_id": "review-f13", "properties": properties}
    url = route + "/actions/" + action
    receipt = data(client, url, "POST", json=body)
    assert receipt["status"] == "applied" and receipt["properties"] == properties
    assert tool(client, "ontology_apply_action", scene_id=name, revision=rev1, action=action, **body) == receipt
    assert data(client, route + "/reviews", params={"revision": rev1}) == [receipt]
    assert not data(client, route + "/reviews", params={"revision": rev2})
    properties["conclusion"] = "改变结论"
    assert client.post("/api/ontology/" + url, json=body).status_code == 409
    # A clean in-memory response alone would miss lost SQLite records on startup.
    lab.restart_ontology()
    assert data(client, route)["revision"] == rev2
    assert data(client, route + "/snapshot", params={"revision": rev1})["scene"]["name"] == draft["name"]
    assert data(client, route + "/reviews", params={"revision": rev1}) == [receipt]
    assert not data(client, route + "/reviews", params={"revision": rev2})


def test_function_input_validation(lab):
    client = lab.onto
    source = {"code": "control_check", "content": (
        "def control_check(snapshot: dict, arguments: dict) -> dict:\n"
        "    return {'result': {'count': 1}}\n")}
    assert data(client, "functions/check", "POST", json=source)["valid"]
    endpoint = "/api/ontology/functions/check"
    assert client.post(endpoint, json=dict(source, content="def invalid(")).status_code == 422
    assert client.post(endpoint, json=dict(source, unknown=True)).status_code == 400
    assert client.post(endpoint, content="{}").status_code == 415
    assert not any(fn["code"] == source["code"] for fn in (data(client, "functions/drafts") or []))
