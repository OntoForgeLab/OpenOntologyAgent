"""Exercise the trusted view and its independent oracle without model credentials."""
from copy import deepcopy
import json
import os
from pathlib import Path
import unittest

from playwright.sync_api import sync_playwright
from build_static import check_script, shell_problem, SourceProblem
from test_static import allocation_check, custom_verification_check, workspace_check, check_record_ids, verify_app_views, PageProblem

ROOT = Path(__file__).resolve().parents[1]
CHROME = Path("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome")


class WorkspaceInteractionTest(unittest.TestCase):
    def test_lineage_stays_readable_with_generated_grid_styles(self):
        with sync_playwright() as pw:
            executable = os.getenv("PLAYWRIGHT_CHROMIUM_EXECUTABLE") or (str(CHROME) if CHROME.is_file() else None)
            if not executable and not Path(pw.chromium.executable_path).is_file():
                self.skipTest("Chromium unavailable")
            browser = pw.chromium.launch(headless=True, executable_path=executable, chromium_sandbox=True)
            page = browser.new_page(offline=True, viewport={"width":1140, "height":800})
            page.set_content("""<aside class="ew-lineage"><dl class="ew-props">
                <div><dt>下游产品</dt><dd>化工商品贸易</dd></div>
                <div><dt>原始完整名称</dt><dd>商品化工-橡胶-合成橡胶-顺丁橡胶</dd></div>
                </dl></aside>""")
            page.add_style_tag(path=str(ROOT / "templates/static/src/evidence-workspace.css"))
            page.add_style_tag(content="""aside {width:260px; margin-left:auto}
                dl {display:grid; grid-template-columns:max-content 1fr}""")
            rows = page.locator(".ew-props > div")
            self.assertGreaterEqual(rows.last.bounding_box()["y"],
                                    rows.first.bounding_box()["y"] + rows.first.bounding_box()["height"])
            self.assertTrue(page.evaluate("document.documentElement.scrollWidth <= window.innerWidth"))
            browser.close()

    def test_script_compiles_as_a_classic_script_without_running_it(self):
        check_script("throw new Error('this must never be evaluated')")
        with self.assertRaisesRegex(SourceProblem, r"第 2 行 Illegal break.*for\.\.\.of") as caught:
            check_script("['a'].forEach(item => {\n  break;\n});")
        self.assertEqual(caught.exception.target, "implementation")
        with self.assertRaises(SourceProblem):
            check_script("return 1;")

    def test_layout_guards_real_containers_and_not_commented_ids(self):
        shell = (ROOT/"templates/static/src/index.html").read_text("utf-8")
        self.assertFalse(shell_problem(shell, "body{}"))
        for fragment in ('<!-- id="result-list" -->', '<section id="result-list"><div id="result-detail"></div></section>',
                         '<section id="result-list"></section><span id="result-list"></span>'):
            broken = shell.replace('<div id="result-list"></div>', fragment)
            self.assertTrue(shell_problem(broken, "body{}"))

    def test_empty_record_failure_teaches_the_same_path_as_the_browser_snapshot(self):
        for filtered, step in [(False, "初始或还原状态"), (True, "当前筛选")]:
            with self.assertRaisesRegex(ValueError, step + r".*快照含 2 条 holding.*snapshot\.record_view\.object_type"):
                check_record_ids([], {"item-1", "item-2"}, "holding", filtered=filtered)

    def test_records_reject_duplicates_substitutions_and_filters_that_do_nothing(self):
        all_items = {"a", "b", "c"}
        check_record_ids(["b", "a", "c"], all_items, "group")
        check_record_ids(["a","c"], all_items, "group", filtered=True)
        for ids, filtered in [(["a","c"],False), (["a","b","x"],False), (["c","b","b","a"],False),
                              ([],True), (["a","b","c"],True), (["a","a"],True), (["x"],True)]:
            with self.subTest(ids=ids, filtered=filtered), self.assertRaises(ValueError):
                check_record_ids(ids, all_items, "group", filtered=filtered)

    def test_capacity_remains_but_published_constraint_prevents_another_household(self):
        sample = json.loads((ROOT / "data/scene-packages/flood-shelter.json").read_text())
        sample["models"] = [json.loads((ROOT / "data/domain-models/emergency-shelter.json").read_text())]
        decision = sample["shelter_decision"] = {
            "id":"domain_plan", "title":"三户方案", "summary":"登记上限已用完", "本轮登记余量":0,
            "closed_site_ids":["s1"], "need":9, "capacity":7, "served":12,
            "assignments":{"h1":"s2","h2":"s2","h4":"s3"}}
        custom = {"name":"登记核验", "version":1, "inputs":[{"code":"limit","label":"登记上限","value":3}]}
        sample["verified_delivery"] = {"function":{"code":"extra","revision":"a"*64},
                                       "scene_revision":"b"*64, "custom":custom, "candidate":decision}
        shell = ROOT / "templates/static/src"
        with sync_playwright() as pw:
            executable = os.getenv("PLAYWRIGHT_CHROMIUM_EXECUTABLE") or (str(CHROME) if CHROME.is_file() else None)
            if not executable and not Path(pw.chromium.executable_path).is_file():
                self.skipTest("Chromium unavailable")
            browser = pw.chromium.launch(headless=True, executable_path=executable, chromium_sandbox=True)
            page = browser.new_page(offline=True)
            page.set_default_timeout(3000)
            page.set_content((shell / "index.html").read_text())
            page.evaluate("""data => {
                const snapshot = document.createElement("script")
                snapshot.type="application/json"
                snapshot.id="scene-snapshot"
                snapshot.textContent=JSON.stringify(data)
                document.body.append(snapshot)
            }""", sample)
            page.add_script_tag(path=str(shell / "evidence-workspace.js"))
            args = (page.locator("#domain-workspace"), {o["id"]:o for o in sample["objects"]}, sample["links"], decision)
            self.assertEqual(allocation_check(*args, custom)["assignments"], decision["assignments"])
            with self.assertRaisesRegex(AssertionError, "可安置"):
                allocation_check(*args)
            browser.close()

    def test_custom_summary_is_scoped_visible_and_text_only(self):
        sample = json.loads((ROOT / "tests/fixtures/catalog.json").read_text())["workspace"]
        evidence = sample["verified_delivery"] = {
            "function": {"code": "budget", "revision": "a" * 64}, "scene_revision": "b" * 64,
            "candidate": {"title": "已核验案例", "rationale": "演练", "verified": {"内置": True}, "served": 4},
        }
        shell = ROOT / "templates/static/src"
        with sync_playwright() as playwright:
            executable = os.getenv("PLAYWRIGHT_CHROMIUM_EXECUTABLE") or (str(CHROME) if CHROME.is_file() else None)
            if not executable and not Path(playwright.chromium.executable_path).is_file():
                self.skipTest("Chromium unavailable")
            browser = playwright.chromium.launch(headless=True, executable_path=executable, chromium_sandbox=True)
            page = browser.new_page(offline=True, viewport={"width": 1140, "height": 800})
            page.set_default_timeout(2500)

            def render():
                page.set_content((shell / "index.html").read_text())
                page.add_style_tag(path=str(shell / "styles.css"))
                page.add_style_tag(path=str(shell / "evidence-workspace.css"))
                page.evaluate("""data => {
                    const el = document.createElement("script");
                    el.type="application/json"; el.id="scene-snapshot";
                    el.textContent=JSON.stringify(data); document.body.append(el)
                }""", sample)
                page.add_script_tag(path=str(shell / "evidence-workspace.js"))
                panel = page.locator(".ew-approved")
                custom_verification_check(panel, evidence)
                return panel

            self.assertNotIn("自定义核验", render().inner_text())
            custom = evidence["custom"] = {"name": "登记核验", "version": 3, "inputs": []}
            self.assertIn("未传入额外参数", render().inner_text())
            custom["inputs"] = [{"code": "limit", "label": "本轮登记上限", "value": 4},
                                {"code": "active", "value": False}, {"code": "site", "value": "<img src=x>"}]
            evidence["candidate"].update({"本轮登记余量": 0, "明细": {"已受理": ["A", "B"]}})
            panel = render()
            self.assertEqual(panel.locator("img").count(), 0)
            self.assertNotIn("内置", panel.inner_text())
            self.assertNotIn("limit", panel.inner_text())
            self.assertTrue(panel.evaluate("e => e.scrollWidth <= e.clientWidth + 1"))
            panel.locator(".ew-custom dd").last.locator("b").first.evaluate("e => e.textContent='1'")
            with self.assertRaisesRegex(AssertionError, "本轮登记余量"):
                custom_verification_check(panel, evidence)
            browser.close()

    def test_scene_defined_controls_and_failures(self):
        sample = json.loads((ROOT / "tests/fixtures/catalog.json").read_text())["workspace"]
        sample["scene"]["kind"] = sample["scene"]["delivery"]["capability"] = "unregistered-example"
        view = sample["scene"]["delivery"]["workspace"]
        sample["objects"][1]["name"] = '<b onclick="alert(1)">书名</b>'
        objects = {item["id"]:item for item in sample["objects"]}
        shell = ROOT / "templates/static/src"
        with sync_playwright() as playwright:
            executable = os.getenv("PLAYWRIGHT_CHROMIUM_EXECUTABLE") or (str(CHROME) if CHROME.is_file() else None)
            if not executable and not Path(playwright.chromium.executable_path).is_file():
                self.skipTest("Chromium unavailable")
            browser = playwright.chromium.launch(headless=True, executable_path=executable, chromium_sandbox=True)
            page = browser.new_page(offline=True)
            page.set_default_timeout(2500)
            page.set_content((shell / "index.html").read_text())
            page.evaluate("""data => {
                const el = document.createElement("script");
                el.type="application/json"; el.id="scene-snapshot";
                el.textContent=JSON.stringify(data); document.body.append(el);
                // Regression: a generated layout labelled its list as a tab
                // and placed the record details outside the workspace.
                const list = document.getElementById("result-list");
                list.textContent = "原始数据";
                list.parentElement.dataset.appView = "plan";
                const detail = document.getElementById("result-detail");
                detail.textContent = "详情数据";
                document.body.append(detail);
                for (const name of ["预警清单", "分组对比"]) {
                    const panel = document.createElement("section");
                    panel.dataset.appView = name;
                    const button = document.createElement("button");
                    button.textContent = "查看";
                    button.onclick = () => button.textContent = "已查看";
                    panel.append(button);
                    document.body.append(panel);
                }
            }""", sample)
            page.add_script_tag(path=str(shell / "evidence-workspace.js"))
            block = page.locator("#domain-workspace")
            self.assertEqual(verify_app_views(page), ["预警清单", "分组对比"])
            tab = page.get_by_role("button", name="预警清单")
            tab.click()
            page.get_by_role("button", name="查看", exact=True).click()
            page.get_by_role("button", name="原始记录", exact=True).click()
            self.assertTrue(page.locator(".workspace #result-list").is_visible())
            self.assertTrue(page.locator("#result-detail").is_visible())
            tab.click()
            self.assertTrue(page.get_by_role("button", name="已查看").is_visible())
            page.locator(".ew-nav button").first.click()
            page.locator("section[data-app-view]").first.evaluate("el => el.replaceChildren()")
            with self.assertRaisesRegex(PageProblem, "没有可读内容"):
                verify_app_views(page)
            page.locator(".ew-nav button").first.click()
            self.assertEqual(workspace_check(block, objects, view), [c["name"] for c in view["cases"]])
            self.assertEqual(block.locator("b[onclick]").count(), 0)
            wrong = deepcopy(view)
            wrong["cases"][0]["expected_totals"]["queue"] = 20
            with self.assertRaisesRegex(AssertionError, "合计核对失败"):
                workspace_check(block, objects, wrong)
            block.get_by_role("button", name="重置筛选").click()
            block.locator("tbody tr td").last.evaluate("el => el.textContent='错误记录'")
            with self.assertRaisesRegex(AssertionError, "展示字段与快照不一致"):
                workspace_check(block, objects, view)
            browser.close()
