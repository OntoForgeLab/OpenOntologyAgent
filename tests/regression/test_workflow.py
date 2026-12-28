"""Browser → coordinator → ontology and Cube → new HTML, with local model responses."""
import io
import json
import re
import time
from zipfile import ZipFile

import pytest
from playwright.sync_api import expect

from checks import EXPECTED, button, exercise_app
from stack import SCENES


def await_run(lab, rid, status, *, task=None, attempt=1):
    deadline = time.monotonic() + 180
    while time.monotonic() < deadline:
        run = lab.api.get("/api/agent/runs/" + rid).raise_for_status().json()
        if run["status"] == status and (task is None or any(
            s["task_id"] == task and s["attempt"] == attempt and s["status"] == "completed"
            for s in run["task_states"]
        )):
            return run
        if run["status"] in {"failed", "cancelled", "completed"} and run["status"] != status:
            break
        time.sleep(.2)
    pytest.fail(f"{rid}: expected {status}, got {run['status']}, {run.get('error')}, {lab.model.errors}")


def create(page, lab, scene, *, pause=False, preview=False):
    lab.model.select(scene, hold=pause)
    before = len(lab.model.calls)
    page.get_by_label("切换业务场景").select_option(scene)
    button(page, "编排设置").click()
    page.get_by_label("由两位专家独立提案", exact=False).check()
    if preview:
        page.get_by_label("每次模型调用前预览并确认").check()
    button(page, "完成").click()
    page.get_by_label("描述需求或粘贴 PRD").fill(lab.model.artifacts["requirements"]["request"])
    button(page, "发送需求").click()
    with page.expect_response(lambda r: r.url.endswith(f"/scenes/{scene}/runs")
                              and r.request.method == "POST") as response:
        button(page, "开始协作").click()
    assert response.value.ok, response.value.text()[:240]
    rid = response.value.json()["id"]
    page.wait_for_url(lab.web + "/#workspace/" + rid)
    page.goto(lab.web + "/#tasks/runs/" + rid)
    if preview:
        confirm = button(page, "确认发送")
        confirm.wait_for()
        assert len(lab.model.calls) == before
        confirm.click()
    if pause:
        try:
            assert lab.model.entered.wait(15), lab.model.errors
            button(page, "暂停").click()
            button(page, "恢复").wait_for()
        finally:
            lab.model.release.set()
        await_run(lab, rid, "paused", task="requirements")
    return rid


def download(page, name):
    with page.expect_download() as saved:
        button(page, name).click()
    return saved.value.path().read_bytes()


def check_a2a(api, run):
    states = {s["task_id"]: s for s in run["task_states"]}
    for step in run["plan"]["tasks"]:
        task = step["task_id"]
        path = "/a2a/" + step["agent_id"]
        card = api.get(path + "/.well-known/agent-card.json", params={"run_id": run["id"]}).raise_for_status().json()
        assert any(task in skill["tags"] for skill in card["skills"])
        remote_id = f"{run['id']}:{task}:{states[task]['attempt']}"
        result = api.post(path, json={"jsonrpc": "2.0", "id": task, "method": "tasks/get",
                                     "params": {"id": remote_id}}).raise_for_status().json()["result"]
        assert result["id"] == remote_id and result["status"]["state"] == "completed"
        assert result["artifacts"][0]["parts"][0]["data"] == states[task]["artifact_ref"]


@pytest.mark.parametrize("scene", SCENES)
def test_new_delivery(page, lab, scene):
    manual = scene == "river-relief"
    start = len(lab.model.errors)
    rid = create(page, lab, scene, pause=manual)
    path = "/api/agent/runs/" + rid
    print(scene, rid)
    if manual:
        with page.expect_response(lambda r: r.url.endswith(path + "/resume") and r.status != 409) as resumed:
            button(page, "恢复").click()
        assert resumed.value.ok
        await_run(lab, rid, "waiting_decision")
        page.get_by_role("button", name=re.compile("^A ·.*已分配 43 人")).click()
        page.get_by_label("裁决依据", exact=True).fill("回归测试选择方案 A，优先整户覆盖")
        button(page, "核对选择").click()
        button(page, "提交裁决").click()
    run = await_run(lab, rid, "completed")
    assert run["scene_id"] == scene and run["discuss"] and run["decision_mode"] == "human"
    assert not lab.model.errors[start:]
    check_a2a(lab.api, run)
    art = {a["artifact_id"]: a["content"] for a in run["artifacts"]}
    assert art["AgentManifest"]["runtime_sha256"] == lab.fingerprint
    assert art["metrics"]["verified_result"]["engine"] == "cube"
    assert art["metrics"]["verified_result"]["model_revision"] == run["scene_revision"]
    assert art["quality"]["ok"] and art["quality"]["observed"] == lab.model.artifacts["quality"]["observed"]
    baseline = EXPECTED[scene]
    assert run["scene_revision"] == baseline["revision"]
    assert art["quality"]["objects_checked"] == baseline["objects"]
    result = art["quality"]["verification"]
    assert result["scene_revision"] == baseline["revision"] and result["function"] == baseline["function"]
    for key in ("option_id", "sha256"):
        assert result[key] == baseline["verification"][key]
    if "summary" in baseline["verification"]:
        assert art[result["option_id"]]["summary"] == baseline["verification"]["summary"]
    assert art["implementation"]["implementation"] == "model-generated JavaScript"
    assert art["shell"]["implementation"] == "model-generated shell"
    if manual:
        assert run["conflicts"][0]["decision"]["option_id"] == "domain_plan"

    with ZipFile(io.BytesIO(download(page, "下载源码"))) as archive:
        assert archive.testzip() is None
        assert {"README.md", "dist/index.html", "src/app.js", "data/snapshot.json"} <= set(archive.namelist())
        assert archive.read("dist/index.html") == lab.api.get(path + "/demo").raise_for_status().content
        assert json.loads(archive.read("data/snapshot.json"))["scene"]["revision"] == run["scene_revision"]
    page.get_by_text("运行回放", exact=True).click()
    raw = download(page, "下载回放")
    replay = json.loads(raw)
    live = lab.api.get(path + "/replay").raise_for_status().json()
    assert replay["run"]["id"] == rid
    # Each serialization gets a new timestamp, including a GET on the same run.
    for payload in (replay, live):
        assert payload["manifest"].pop("exported_at")
    assert replay == live
    events = [e["type"] for e in replay["events"]]
    required = ["run_created", "mcp_call", "a2a_message", "delivery_verified", "run_completed"]
    assert set(required) <= set(events)
    if manual:
        assert events.count("run_resumed") == 1
        order = ["run_paused", "run_resumed", "conflict_detected", "conflict_decided", "run_completed"]
        assert sorted(order, key=events.index) == order
    page.goto(lab.web + "/#tasks/runs")
    page.get_by_label("选择回放文件").set_input_files(
        {"name": "replay.json", "mimeType": "application/json", "buffer": raw})
    page.get_by_role("heading", name="文件回放").wait_for()
    expect(page.locator('input[type="range"]')).to_have_attribute("max", str(len(events)))
    page.goto(lab.web + "/#workspace/" + rid)
    button(page, "依赖图").click()
    page.get_by_role("button", name=re.compile("^沿关系验算指标")).click()
    expect(page.get_by_role("region", name="任务产物")).to_contain_text(art["metrics"]["metric_id"])
    page.get_by_role("link", name="打开应用").click()
    exercise_app(page, scene)

    if manual:
        # Redo just the quality gate. Already approved work must stay pinned.
        page.goto(lab.web + "/#tasks/runs/" + rid)
        page.get_by_role("button", name=re.compile("^构建应用并验证业务交互")).click()
        button(page, "重做任务").click()
        second = await_run(lab, rid, "completed", task="quality", attempt=2)
        assert second["scene_revision"] == run["scene_revision"]
        assert [s["task_id"] for s in second["task_states"] if s["attempt"] > 1] == ["quality"]


def test_cancel_paused_run(page, lab):
    rid = create(page, lab, "river-relief", pause=True, preview=True)
    page.once("dialog", lambda dialog: dialog.accept())
    button(page, "取消").click()
    await_run(lab, rid, "cancelled")
    path = "/api/agent/runs/" + rid
    assert lab.api.post(path + "/resume").status_code == 409
    assert lab.api.get(path + "/source/download").status_code == 404
    events = [event["type"] for event in lab.api.get(path + "/replay").json()["events"]]
    assert events[-1] == "run_cancelled"
    order = ["model_request_preview", "model_request_approved", "model_request", "run_paused", "run_cancelled"]
    assert sorted(order, key=events.index) == order
