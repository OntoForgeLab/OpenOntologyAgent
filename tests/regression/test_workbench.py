"""Administrator and reader journeys in the actual React workbench."""
import json
import re

import httpx
import pytest
from playwright.sync_api import expect

from checks import button, data, exercise_app, tool
from stack import ROOT, SCENES


def test_login_return_and_logout(browser_page, lab):
    page = browser_page
    with httpx.Client(base_url=lab.web, trust_env=False) as guest:
        assert guest.get("/api/agent/runs").status_code == 401
    page.goto(lab.web + "/#tasks/runs")
    page.locator("#login-username").fill(lab.auth[0])
    page.locator("#login-password").fill("invalid-test-password")
    page.locator(".login-submit").click()
    expect(page.get_by_role("alert")).to_be_visible()
    page.locator("#login-password").fill(lab.auth[1])
    page.locator(".login-submit").click()
    page.wait_for_url(lab.web + "/#tasks/runs")
    page.reload()
    expect(button(page, "新建任务")).to_be_visible()
    button(page, "退出登录").click()
    page.wait_for_url(lab.web + "/#login")
    expect(page.locator("#login-password")).to_be_visible()
    page.goto(lab.web + "/#tasks/runs")
    page.wait_for_url(lab.web + "/#login")
    expect(page.locator("#login-password")).to_be_visible()


def test_domain_and_scene_publish(page, lab):
    page.goto(lab.web + "/#ontology/models/delta-relief/metrics")
    expect(page.get_by_text("可用床位合计", exact=True)).to_be_visible()
    page.get_by_label("选择领域模型").set_input_files(ROOT / "data/domain-models/delta-relief.json")
    dialog = page.get_by_role("dialog")
    expect(dialog).to_contain_text("6 种对象 · 5 种关系 · 4 项指标")
    button(dialog, "导入领域模型").click()
    expect(page.get_by_text("领域模型已导入", exact=True)).to_be_visible()
    page.goto(lab.web + "/#ontology/scenes")
    page.get_by_label("选择场景包").set_input_files(ROOT / "data/scene-packages/river-relief.json")
    expect(dialog).to_contain_text("110 个对象 · 178 条链接")
    copy = "example-river-ui"
    page.get_by_placeholder("填写新编码，保留原场景和草稿").fill(copy)
    button(dialog, "预览副本").click()
    button(dialog, "导入场景包").click()
    page.wait_for_url(lab.web + "/#ontology/scenes/" + copy)
    first = data(lab.onto, "scenes/" + copy)
    button(page, "编辑配置").click()
    page.locator('[aria-label="每处预留量"]').fill("2")
    button(page, "保存并发布").click()
    expect(page.get_by_text("场景已保存并发布", exact=True)).to_be_visible()
    second = data(lab.onto, "scenes/" + copy)
    original = data(lab.onto, "scenes/river-relief")
    assert first["revision"] != second["revision"]
    for scene, capacity in [(second, 38), (first, 43), (original, 43)]:
        result = tool(lab.onto, "ontology_run_function", scene_id=scene["id"],
                      revision=scene["revision"], arguments={"operation": "prepare"})
        assert result["result"]["summary"]["可用容量"] == capacity
    button(page, "新桥社区 F01").click()
    expect(button(page, "新桥社区 F01 成员1")).to_be_visible()
    expect(button(page, "澜江跨区协同桌面演练")).to_be_visible()


def test_function_draft_trial_publish(page, lab):
    client = lab.onto
    scene = data(client, "scenes/river-relief")
    lab.model.select("river-relief")
    plan = lab.model.artifacts["domain_plan"]
    page.goto(lab.web + "/#ontology/create-function/river-relief")
    page.get_by_placeholder("填写业务含义").fill("回归方案核验")
    page.get_by_placeholder("与 Python 函数名一致").fill("check_plan")
    page.locator('[aria-label="函数说明"]').fill("在原有整户核验基础上检查提案")
    expect(page.locator('[aria-label="Python 源码"]')).to_have_value(re.compile(r"def check_plan\("))
    button(page, "保存并调试").click()
    expect(button(page, "发布函数")).to_be_disabled()
    draft, = [fn for fn in data(client, "functions/drafts") if fn["code"] == "check_plan"]
    assert draft["base_function"] == scene["delivery"]["validation"]["function"]
    assert client.post("/api/ontology/functions/check_plan/publish",
                       json={"version": draft["version"]}).status_code == 409
    button(page, "运行调试").click()
    expect(page.locator("body")).to_contain_text("可用容量 43")
    page.locator("#fn-proposal").fill(json.dumps({"assignments": plan["assignments"]}))
    button(page, "核验方案").click()
    expect(page.locator("body")).to_contain_text("已分配 43 人，待分配 10 人。费用 1049 元")
    button(page, "发布函数").click()
    button(page, "确认发布").click()
    page.wait_for_url(lab.web + "/#ontology/functions/check_plan/" + draft["revision"])
    assert any(fn["revision"] == draft["revision"] and fn["status"] == "published"
               for fn in data(client, "functions"))
    assert not any(fn["code"] == draft["code"] for fn in data(client, "functions/drafts") or [])
    assert data(client, "scenes/river-relief")["revision"] == scene["revision"]


def test_create_role_and_team(page, lab):
    page.goto(lab.web + "/#agents/create")
    page.locator('[aria-label="角色名称"]').fill("回归领域专家")
    page.locator('[aria-label="Agent 编码"]').fill("expert-regression")
    button(page, "保存配置").click()
    page.wait_for_url(lab.web + "/#agents/directory/expert-regression")
    expect(page.locator("body")).to_contain_text("ontology_query_objects")
    page.goto(lab.web + "/#agents/teams")
    button(page, "新建团队").click()
    drawer = page.locator(".arco-drawer")
    drawer.locator("input.arco-input").nth(1).fill("回归联调团队")
    page.get_by_placeholder("添加领域、指标和来源核验专家").click()
    for name in ("回归领域专家", "指标建模专家", "来源核验"):
        page.locator(".arco-select-option").filter(has_text=name).click()
    drawer.get_by_text("团队编码", exact=True).click()
    button(page, "保存").click()
    expect(page.get_by_text("回归联调团队", exact=True)).to_be_visible()
    team, = [t for t in lab.api.get("/api/agent/teams").json() if t["name"] == "回归联调团队"]
    assert set(team["agent_ids"]) == {"product", "architect", "frontend", "developer", "tester",
                                     "expert-regression", "metrics", "source-review"}


def test_model_connection_and_routing(page, lab):
    page.goto(lab.web + "/#agents/models")
    button(page, "新增模型").click()
    for label, value in (("配置名称", "本地备用"), ("服务地址", lab.gateway), ("请求模型名", "fixture-backup")):
        page.locator(f'[aria-label="{label}"]').fill(value)
    button(page, "保存配置").click()
    expect(button(page, "设为默认")).to_be_visible()
    button(page, "测试连接").click()
    expect(page.locator("body")).to_contain_text("连接成功")
    assert lab.model.calls[-1] == "fixture-backup"
    routing = "/api/agent/models/routing"
    old = lab.api.get(routing).json()
    try:
        button(page, "模型调度策略").click()
        button(page, "统一模型").click()
        button(page, "设为新任务默认").click()
        button(page, "保存策略").click()
        expect(page.locator("body")).to_contain_text("模型调度策略已保存")
        saved = lab.api.get(routing).json()
        assert saved["default_mode"] == "unified" and saved["version"] == old["version"] + 1
        assert lab.api.put(routing, json=old).status_code == 409
    finally:
        current = lab.api.get(routing).json()
        if current != old:
            lab.api.put(routing, json=dict(old, version=current["version"])).raise_for_status()


@pytest.mark.parametrize("scene", SCENES)
def test_published_app_and_new_task_drawer(page, lab, scene):
    page.goto(lab.web + "/#overview")
    case, = (ROOT / "examples" / scene).glob("run-*/replay.json")
    replay = json.loads(case.read_bytes())
    link = f"#applications/release/{scene}/{case.parent.name}"
    page.locator(f'a[aria-label][href="{link}"]').click()
    exercise_app(page, scene)
    page.get_by_text("发起新任务", exact=True).click()
    expect(button(page, "开始研发")).to_be_enabled()
    expect(page.locator("body")).to_contain_text(replay["run"]["scene_revision"][:12])
    button(page, "取消").click()
    expect(button(page, "开始研发")).not_to_be_visible()
