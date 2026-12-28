"""Verify the generated record browser and the bound business capability offline."""
import argparse
import json
import math
import os
from pathlib import Path
import re
from urllib.parse import urlsplit

from playwright.sync_api import Error as PlaywrightError, expect, sync_playwright

ROOT = Path(__file__).resolve().parents[1]
# Exported apps keep the standalone source bundle layout.
TEMPLATE = ROOT / ("templates" if (ROOT / "templates").is_dir() else "app-baseline") / "static" / "src"
# Mirrors build_static.ALLOWED_HOSTS: enhancement only, never a hard dependency.
ALLOWED_HOSTS = {"cdn.jsdelivr.net", "unpkg.com", "cdnjs.cloudflare.com"}
SHELL_IDS = ("app-title", "app-description", "filter-bar", "summary", "result-list", "result-detail")


def impact_check(block, objects, links):
    products = block.locator('[data-control="product"]')
    initial = products.input_value()
    if block.locator(".op-board").count():
        branches = block.locator("[data-branch]")
        if branches.count():
            key = branches.last.get_attribute("data-branch")
            ids = {e["source"] for e in links if e["type"] == "operates" and e["target"] == key}
            branches.last.click()
            expect(block.locator("tbody tr")).to_have_count(len(ids))
            block.locator('[data-choice="matrix"]').click()
            expect(block.locator(".op-matrix")).to_be_visible()
            block.locator('[data-choice="flows"]').click()
        block.locator('[data-control="price"]').press("End")
        expect(block.locator(".op-assumption b")).to_have_text("+12.50%")
        block.locator(".op-toolbar").first.get_by_role("button", name="还原").click()
        assert products.input_value() == initial
    subjects = {e["target"] for e in links if e["type"] == "subject"}
    observed = set()
    for product in dict.fromkeys([products.input_value(), *sorted(subjects), products.locator("option").last.get_attribute("value")]):
        products.select_option(product)
        downstream = {edge["target"] for edge in links if edge["type"] == "downstream" and edge["source"] == product}
        candidates = {edge["source"] for edge in links if edge["type"] == "operates" and edge["target"] in downstream}
        expect(block.locator("tbody tr")).to_have_count(len(candidates))
        actual = block.locator("tbody tr td:first-child button").evaluate_all("(nodes) => nodes.map(n => n.dataset.object)")
        assert set(actual) == candidates, "候选企业与图谱路径不符"
        if product in subjects:
            observed.update(actual)
        if actual:
            block.locator("tbody tr td:first-child button").first.click()
            expect(block.locator(".ew-lineage h3")).to_have_text(objects[actual[0]]["name"])
    return {"candidate_ids": sorted(observed)}


def allocation_check(block, objects, links, decision=None, custom=None):
    homes = {key:item for key,item in objects.items() if item["type"] == "household"}
    sites = {key:item for key,item in objects.items() if item["type"] == "shelter"}
    if decision:
        excluded = set(decision.get("closed_site_ids") or decision.get("closed_ids") or [])
        if decision.get("closed"):
            excluded.add(decision["closed"])
        for key in excluded:
            sites.pop(key)
        assert decision["title"] in block.inner_text(), "应用没有展示所选方案"
    eligible = {(edge["source"],edge["target"]) for edge in links if edge["type"] == "eligible"}
    control = block.locator('[data-control="closed"]')
    original = {}
    for closed in ["", *sites, ""]:
        control.select_option(closed)
        rows = block.locator("tbody tr")
        expect(rows).to_have_count(len(homes))
        usage = {}
        assigned = {}
        waiting = {}
        seen = set()
        for row in rows.all():
            household = row.locator("td").nth(0).locator("button").get_attribute("data-object")
            assert household in homes and household not in seen, "出现未知家庭或重复安置"
            seen.add(household)
            site_button = row.locator("td").nth(3).locator("button")
            if not site_button.count():
                waiting[household] = row.locator("td").last
                continue
            site = site_button.get_attribute("data-object")
            assert site != closed and site in sites
            assert not eligible or (household, site) in eligible
            assert not homes[household]["properties"]["accessible"] or sites[site]["properties"]["accessible"]
            assigned[household] = site
            usage[site] = usage.get(site, 0) + homes[household]["properties"]["people"]
        assert all(value <= sites[key]["properties"]["capacity"] for key,value in usage.items())
        for household, home in homes.items():
            if household in assigned:
                continue
            p = home["properties"]
            has_space = any(key != closed and (not eligible or (household, key) in eligible)
                           and (not p["accessible"] or site["properties"]["accessible"])
                           and site["properties"]["capacity"] - usage.get(key, 0) >= p["people"]
                           for key, site in sites.items())
            if has_space:
                # Physical capacity alone cannot determine whether an extension
                # permits another household. Quality re-runs the pinned function
                # against the exact mapping captured below, outside the browser.
                assert custom and decision, "仍有可安置的完整家庭"
                expect(waiting[household]).to_contain_text("重新核验" if closed else custom["name"])
        if not closed:
            if original:
                assert assigned == original, "恢复原场所后名单发生变化"
            original = assigned
            if decision:
                assert assigned == decision["assignments"], "逐户名单与裁决方案不一致"
                assert sum(usage.values()) == decision["served"], "安置总人数与裁决方案不一致"
        else:
            assert all(assigned.get(h) == s for h,s in original.items() if s != closed)
            if custom:
                assert assigned == {h:s for h,s in original.items() if s != closed}, "离线影响预览擅自重排"
                expect(block.locator(".ew-preview")).to_contain_text("尚未重新分配")
        expect(block.locator(".ew-stats strong").first).to_have_text(str(sum(usage.values())))
    return {"assignments": original}


def recovery_check(block, objects, links):
    control = block.locator('[data-control="date"]')
    for date_value in dict.fromkeys([control.input_value(), control.locator("option").first.get_attribute("value")]):
        control.select_option(date_value)
        known = {key for key, row in objects.items() if row["type"] == "milestone" and row["properties"]["date"] <= date_value}
        rows = block.locator("tbody tr")
        expect(rows).to_have_count(len(known))
        actual = rows.locator("td:nth-child(2) button").evaluate_all("(nodes) => nodes.map(n => n.dataset.object)")
        assert set(actual) == known
    service = block.locator('[data-control="service"]')
    if service.locator("option").count() > 1:
        key = service.locator("option").nth(1).get_attribute("value")
        service.select_option(key)
        affected = {e["source"] for e in links if e["type"] == "evaluates-service" and e["target"] == key}
        expect(block.locator("tbody tr")).to_have_count(len(known & affected))


CHECKS = {"supply-impact": impact_check, "shelter-allocation": allocation_check, "service-recovery": recovery_check}


def verify_dispatch(objects, links, policy, inputs, assigned, seen):
    """Independent browser oracle based on raw model fields, never the precomputed network."""
    endpoints = {(r["type"], r["source"]):r["target"] for r in links}
    def props(k):
        return objects[k]["properties"]

    hubs = {k:props(k)[policy["capacity"]]-policy["reserve"] for k,o in objects.items() if o["type"]=="hub"}
    routes = {(endpoints["departs", k], endpoints["arrives", k]):k for k,o in objects.items() if o["type"]=="lane"}
    groups = {}
    for key,obj in objects.items():
        if obj["type"] == "job":
            unit = props(key)[policy["group"]] if policy["together"] else key
            groups.setdefault(unit, []).append(key)
    assert set(groups) == seen, "应用没有列出所有分配单元"
    assert all(assigned.get(k) == v for k,v in inputs.get("locked_assignments", {}).items()), "锁定去向改变"
    money = carbon = weight = longest = served = 0
    total = sum(props(k)[policy["demand"]] for group in groups.values() for k in group)
    for item, dest in assigned.items():
        assert dest in hubs and dest not in inputs.get("closed_hubs", []), "使用了不存在或已停用的节点"
        requirements = groups[item]
        priority = max(props(k)[policy["priority"]] for k in requirements)
        for k in requirements:
            qty = props(k)[policy["demand"]]
            hubs[dest] -= qty
            assert hubs[dest] >= 0, "页面分配超出可用容量"
            for rule in policy.get("checks") or []:
                l, r = props(k)[rule["demand"]], props(dest)[rule["supply"]]
                assert {"requires": lambda: not l or r, "equals": lambda: l==r, "gte": lambda: l>=r,
                        "lte": lambda: l<=r}[rule["operator"]](), rule["name"]
            line = routes[endpoints["starts", k],dest]
            assert line not in inputs.get("closed_lanes", []), "使用了中断的线路"
            duration = props(line)["minutes"]+inputs.get("delay_minutes", 0)
            assert duration <= props(k)[policy["deadline"]], "页面方案超过抵达时限"
            served += qty
            longest = max(longest, duration)
            weight += priority*qty
            money += qty*props(line)["rate"]
            carbon += qty*props(line)["carbon"]
    assert money <= inputs.get("budget", policy["budget"]), "页面方案超出预算"
    return {"完成量":served, "待分配量":total-served, "优先级加权量":weight, "费用（元）":money,
            "排放（kg）":carbon, "最长用时（分钟）":longest}


def dispatch_check(block, objects, snapshot, cases):
    proof = snapshot["verified_delivery"]
    inputs = proof["inputs"]
    policy = snapshot["scene"]["delivery"]["dispatch"]
    def read(changes=None):
        rows = block.locator(".op-table tbody tr").evaluate_all("""rows=>rows.map(r=>{
            const name=r.querySelector('[data-job]'), dest=r.querySelector('[data-destination]');
            return [name.dataset.job,name.textContent,dest.dataset.destination,dest.textContent];
        })""")
        seen, assigned = set(), {}
        for key, label, dest, value in rows:
            assert key not in seen and label == objects[key]["name"], "重复或不正确的分配单元"
            seen.add(key)
            if dest:
                assert objects[dest]["name"] in value, "页面去向与核验编码不一致"
                assigned[key] = dest
            else:
                assert value == "待分配"
        totals = verify_dispatch(objects, snapshot["links"], policy, {**inputs, **(changes or {})}, assigned, seen)
        shown = [int(s.replace("¥", "").replace(",", "")) for s in block.locator(".op-stat strong").all_text_contents()]
        assert shown == [totals[k] for k in ("完成量","待分配量","费用（元）","排放（kg）","最长用时（分钟）")], "图表与实际去向不符"
        return assigned, totals

    initial, totals = read()
    assert totals == proof["candidate"]["verified"] and initial == proof["candidate"]["assignments"], "独立复算结果不符"
    expect(block.locator("[data-node]")).to_have_count(sum(o["type"] in {"origin","hub"} for o in objects.values()))
    block.locator('[data-choice="time"]').click()
    expect(block.locator("[data-job-time]")).to_have_count(len(proof["candidate"]["rows"]))
    block.locator('[data-choice="map"]').click()
    cases.extend(["independent-allocation", "map-nodes", "arrival-chart"])
    if (comparison := snapshot.get("case_comparison")) and not proof.get("custom"):
        for offer in comparison["plans"]:
            block.page.locator('[data-control="comparison"]').click()
            block.locator('[data-inspect-offer="'+offer["id"]+'"]').click()
            assert read() == (offer["assignments"], offer["verified"]), "图上提案不等于经核验的原始方案"
        block.page.locator('[data-control="comparison"]').click()
        block.locator("[data-final]").click()
        assert read() == (initial, totals), "查看提案后未能还原最终选择"
        cases.append("compare-map")
    if proof.get("custom"):
        expect(block.locator('[data-control="budget"]')).to_be_disabled()
        return {"assignments":initial}
    locked = inputs.get("locked_assignments", {})
    stops = set(initial.values()) - set(locked.values())
    if stops:
        stop = sorted(stops)[0]
        block.locator('[data-hub="'+stop+'"]').click()
        block.locator('[data-action="toggle-hub"]').click()
        changed, _ = read({"closed_hubs":[*inputs.get("closed_hubs", []), stop]})
        assert stop not in changed.values() and initial != changed
        block.locator('[data-action="reset"]').click()
        assert read()[0] == initial, "还原后没有恢复交付数据"
        cases.append("disruption-restore")
    if not locked and initial:
        routes = block.locator(".is-used[data-lane]")
        key = routes.first.get_attribute("data-lane")
        block.locator('[data-control="route"]').select_option(key)
        block.locator('[data-action="toggle-lane"]').click()
        changed, _ = read({"closed_lanes":[*inputs.get("closed_lanes", []),key]})
        assert changed != initial, "停用在用线路未更新名单"
        block.locator('[data-action="reset"]').click()
        if inputs.get("budget",policy["budget"]) > 0:
            block.locator('[data-control="budget"]').press("Home")
            assert read({"budget":0})[1]["费用（元）"] == 0
            block.locator('[data-action="reset"]').click()
            cases.append("budget-restore")
        assert read()[0] == initial
        cases.append("route-interruption")
    return {"assignments":initial}


def workspace_check(block, objects, spec):
    """Derive expected results from the published snapshot independently of the DOM."""
    rows = [o for o in objects.values() if o["type"] == spec["object_type"]]
    if spec.get("sort_desc"):
        rows.sort(key=lambda o: o["properties"][spec["sort_desc"]], reverse=True)
    reset = block.get_by_role("button", name="重置筛选", exact=True)
    filters = spec.get("filters", [])
    totals = spec.get("totals", [])
    expect(block.get_by_role("heading", name=spec["title"], exact=True)).to_be_visible()

    def verify(case):
        name = case["name"]
        query = case.get("query", "").strip().lower()
        selected = [o for o in rows if query in o["name"].lower()
                    and all(o["properties"][k] == v for k, v in case.get("filters", {}).items())
                    and ("minimum" not in case or o["properties"][spec["minimum_field"]] >= case["minimum"])]
        ids = [o["id"] for o in selected]
        if "expected_ids" in case and ids != case["expected_ids"]:
            raise AssertionError(f"{name} 的预期名单与快照不符，按配置复算为 {ids[:15]}")
        table = block.locator("tbody tr")
        actual = table.evaluate_all("""rows => rows.map(row => [
            row.querySelector('button[data-object]')?.dataset.object,
            ...Array.from(row.cells, cell => cell.textContent)])""")
        expected = [[o["id"], o["name"], *[("是" if v else "否") if isinstance(v, bool) else str(v)
                     for v in (o["properties"][key] for key in spec["columns"])]] for o in selected]
        if actual != expected:
            raise AssertionError(f"{name} 的行、顺序或展示字段与快照不一致")
        values = block.locator(".ew-stats strong").all_text_contents()
        if len(values) != len(totals)+1 or int(values[0]) != len(ids):
            raise AssertionError(f"{name} 匹配条数错误")
        for key, raw in zip(totals, values[1:]):
            value = math.fsum(o["properties"][key] for o in selected)
            target = case.get("expected_totals", {}).get(key, value)
            if not math.isclose(value, target, abs_tol=1e-8) or not math.isclose(
                    float(raw.replace(",", "")), value, abs_tol=0.000001):
                raise AssertionError(f"{name} 的 {key} 合计核对失败，复算值为 {value}")
        if selected:
            table.last.locator("button[data-object]").click()
            expect(block.locator(".ew-lineage h3")).to_have_attribute("data-object-id", ids[-1])
        else:
            expect(block.locator(".ew-lineage h3")).to_have_count(0)
            expect(block.get_by_text("未找到符合条件的记录", exact=False)).to_be_visible()

    verify({"name":"初始视图"})
    if spec.get("group_by"):
        group = block.locator("button[data-group]").first
        value = group.get_attribute("data-group")
        group.click()
        verify({"name":"分组联动", "filters":{spec["group_by"]: value}})
    for case in spec["cases"]:
        reset.click()
        for k, v in case.get("filters", {}).items():
            block.locator("select").nth(filters.index(k)).select_option(value=v)
        if "query" in case:
            block.locator('[data-control="query"]').fill(case["query"])
        if "minimum" in case:
            block.locator('[data-control="minimum"]').fill(str(case["minimum"]))
        verify(case)
    reset.click()
    verify({"name":"恢复初始视图"})
    return [case["name"] for case in spec["cases"]]


def custom_verification_check(panel, evidence):
    summary = panel.locator(".ew-custom")
    custom = evidence.get("custom")
    if not custom:
        assert not summary.count(), "普通方案不应显示自定义核验"
        return
    expect(summary).to_be_visible()
    expect(summary.locator(".ew-custom-caption span")).to_have_text(f"{custom['name']} · v{custom['version']}")
    standard = {"rows", "served", "waiting", "summary", "verified", "assignments", "title", "rationale",
                "risk", "objective", "preferred", "reason", "conflict", "id", "producer", "proposer",
                "decision", "function", "validation", "revision", "result", "violation"}
    inputs = [(item.get("label") or item["code"], item["value"]) for item in custom["inputs"]]
    outputs = [(k, v) for k, v in evidence["candidate"].items() if k not in standard]
    expect(summary.locator("dt")).to_have_text(["现场参数", "质量复算"])
    for i, (expected, empty) in enumerate(((inputs, "未传入额外参数"), (outputs, "通过"))):
        values = summary.locator("dd").nth(i)
        expect(values).to_be_visible()
        if not expected:
            expect(values).to_have_text(empty)
            continue
        items = values.locator(":scope > span")
        assert items.count() == len(expected), "自定义核验字段数量不一致"
        for item, (label, value) in zip(items.all(), expected):
            expect(item.locator("span")).to_have_text(label)
            expect(item.locator("b")).to_be_visible()
            text = item.locator("b").text_content()
            if isinstance(value, bool):
                valid = text == ("是" if value else "否")
            elif value is None or value == "":
                valid = text == "未填写"
            elif isinstance(value, str):
                valid = text == value
            else:
                actual = json.loads(text)
                valid = not isinstance(actual, bool) and actual == value
            assert valid, f"自定义核验字段 {label} 与快照不一致"


def check_record_ids(actual, expected, typ, *, filtered=False):
    if not actual:
        step = "当前筛选" if filtered else "初始或还原状态"
        raise ValueError(f"原始记录范围有误。{step}显示 0 条，快照含 {len(expected)} 条 {typ}。"
                         "先用 snapshot.objects.filter(o => o.type === snapshot.record_view.object_type) "
                         "获取全量记录。主类型只在 record_view.object_type 中，不能读快照顶层字段。"
                         "逐项筛选时对比对象 ID 和选项值，不能对比显示名。")
    if any(not isinstance(key, str) or key not in expected for key in actual):
        raise ValueError(f"原始记录范围有误。请直接从 snapshot.objects 取 type 为 {typ} 的记录，"
                         "data-id 必须是主对象 ID，不能套用其他页面的业务关系筛选或替换类型")
    if len(set(actual)) != len(actual):
        raise ValueError("原始记录中同一主对象出现多次，关联路径只放在明细中")
    if filtered and len(actual) >= len(expected):
        raise ValueError("原始记录筛选未缩小范围，请提供按名称或 ID 精确定位的选项")
    if not filtered and set(actual) != expected:
        raise ValueError(f"原始记录初始及还原状态必须包含全部 {len(expected)} 条 {typ}，"
                         f"当前仅 {len(actual)} 条。样例、候选名单和关联均不能缩小主对象范围")


class PageProblem(ValueError):
    def __init__(self, target, code, error):
        super().__init__(str(error)[:1100])
        self.target, self.code = target, code


def verify_records(page, objects, contract):
    typ = contract["object_type"]
    expected = {k for k, obj in objects.items() if obj["type"] == typ}
    if not expected or contract["count"] != len(expected):
        raise ValueError("原始记录类型和快照全量计数不一致")
    rows = page.locator('#result-list button[data-test="result"]')
    def read(filtered=False):
        ids = rows.evaluate_all("items => items.map(b=>b.getAttribute('data-id'))")
        if not ids and page.locator('#result-detail button[data-test="result"]').count():
            raise PageProblem("implementation", "records:misplaced",
                              "记录按钮被放进了 #result-detail。请把列表按钮添加到 #result-list，详情区只展示选中项。")
        check_record_ids(ids, expected, typ, filtered=filtered)
        return ids

    select = page.locator('#filter-bar select[data-test="primary-filter"]')
    expect(select).to_be_visible()
    if select.input_value() != "all":
        raise ValueError('原始记录页的初始选项必须为 value="all"')
    actual = read()
    def detail():
        row = rows.first
        expect(row).to_be_visible()
        key = row.get_attribute("data-id")
        row.click()
        text = page.locator("#result-detail").inner_text()
        if not text.strip() or objects[key]["name"] not in text:
            raise ValueError("点击原始记录后，请在 #result-detail 显示本行完整名称和相应的明细")

    detail()
    narrowed = []
    if len(actual) > 1:
        options = select.locator("option").evaluate_all(
            "items => items.filter(o=>!o.disabled && o.value && o.value!=='all').map(o=>o.value)")
        if not options:
            raise ValueError("原始记录需要至少一个有效筛选值。保留 all 后，遍历每个主对象，"
                             "以其 ID 为选项值、名称为显示文字，按选中 ID 定位。")
        # A category may legitimately contain every row. Exercise several
        # positions, verify that each selection stays in scope and require
        # at least one useful narrowing. Do not depend on option order.
        checks = dict.fromkeys(options[:3] + [options[len(options)//2]] + options[-2:])
        for value in checks:
            select.select_option(value)
            ids = rows.evaluate_all("items => items.map(b=>b.getAttribute('data-id'))")
            if len(ids) == len(expected):
                check_record_ids(ids, expected, typ)
            else:
                check_record_ids(ids, expected, typ, filtered=True)
                if not narrowed:
                    narrowed = ids
                    detail()
            select.select_option("all")
            read()
        if not narrowed:
            raise ValueError("各次筛选均返回全部原始记录，请增加按主对象名称和 ID 定位单条记录的选项")
    return {"object_type":typ, "ids":sorted(actual), "filtered_ids":sorted(narrowed)}


def verify_app_views(page):
    """Check navigation and visible content, without assuming a business-specific UI."""
    panels = page.locator("section[data-app-view]")
    tabs = page.locator('.ew-nav button[data-control="app-view"]')
    count = panels.count()
    if not count and not tabs.count():
        return []
    titles = tabs.all_text_contents()
    all_tabs = page.locator(".ew-nav button").all_text_contents()
    if count != len(titles) or any(not name.strip() or all_tabs.count(name) != 1 for name in titles):
        raise PageProblem("implementation", "app-view:title", "新增页签需要非空且不与已有页签重复的名称。")
    try:
        for i, name in enumerate(titles):
            tabs.nth(i).click()
            panel = page.locator("section[data-app-view]:not([hidden])")
            expect(panel).to_have_count(1)
            expect(panel).to_have_attribute("aria-label", name)
            if not panel.inner_text().strip():
                raise PageProblem("implementation", "app-view:empty", f"新增页签「{name}」没有可读内容。")
            expect(panel).to_be_visible()
            expect(page.locator("#domain-workspace")).to_be_hidden()
            expect(page.locator("#result-list")).to_be_hidden()
            expect(page.locator("#result-detail")).to_be_hidden()
        page.locator(".ew-nav button").first.click()
        expect(page.locator("#domain-workspace")).to_be_visible()
        expect(panels.filter(visible=True)).to_have_count(0)
    except (AssertionError, PlaywrightError) as exc:
        raise PageProblem("implementation", "app-view:navigation", f"新增页签切换失败。{exc}") from exc
    return titles


def shell_checks(page):
    """Check custom-shell anchors and desktop layout before the business suite."""
    for element_id in SHELL_IDS:
        expect(page.locator(f"#{element_id}")).to_have_count(1)
    assert (page.text_content("#app-title") or "").strip(), "页面标题为空"
    assert (page.text_content("#app-description") or "").strip(), "页面说明为空"
    overflow = page.evaluate("() => document.documentElement.scrollWidth - window.innerWidth")
    assert overflow <= 1, f"1140px 桌面视口出现横向溢出 {overflow}px"


def run(root):
    snapshot = json.loads((root / "data/snapshot.json").read_text(encoding="utf-8"))
    scene = snapshot["scene"]
    kind = scene.get("delivery", {}).get("capability") or scene["kind"]
    objects = {row["id"]: row for row in snapshot["objects"]}
    spec = scene.get("delivery", {}).get("workspace")
    cases = []
    if kind != "resource-dispatch" and kind not in CHECKS and not spec:
        raise ValueError(f"业务能力未注册 {kind}")
    executable = os.getenv("PLAYWRIGHT_CHROMIUM_EXECUTABLE")
    chrome = Path("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome")
    if not executable and chrome.is_file():
        executable = str(chrome)
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True, executable_path=executable, chromium_sandbox=True)
        page = browser.new_page(offline=True, viewport={"width": 1140, "height": 800})
        page.set_default_timeout(5000)
        errors = []
        # A designed shell may enhance itself from an allowlisted CDN. Offline Chromium
        # cannot reach it, so those requests are cut silently: the page must stay usable.
        def block_request(route):
            host = urlsplit(route.request.url).hostname or ""
            if host not in ALLOWED_HOSTS:
                errors.append(f"页面请求了未放行的外部资源 {host}")
            route.abort()
        page.route(re.compile(r"^https?:"), block_request)
        page.on("pageerror", lambda exc: errors.append(str(exc)))
        page.goto((root / "dist/index.html").resolve().as_uri())
        if errors:
            raise PageProblem("implementation", "script:" + errors[0][:100], errors[0])
        if (root / "src/index.html").read_text(encoding="utf-8") != (TEMPLATE / "index.html").read_text(encoding="utf-8"):
            try:
                shell_checks(page)
            except (AssertionError, PlaywrightError) as exc:
                raise PageProblem("shell", "layout:" + str(exc).partition("\n")[0][:100], exc) from exc
            cases.extend(["shell-contract", "desktop-overflow"])
        # Custom shells must run the same business, proposal, chart and record checks.
        block = page.locator("#domain-workspace")
        observed = {}
        if evidence := snapshot.get("verified_delivery"):
            panel = block.locator(".ew-approved")
            expect(panel).to_be_visible()
            assert evidence["candidate"]["title"] in panel.inner_text(), "交付方案名称不一致"
            custom_verification_check(panel, evidence)
            if evidence.get("custom"):
                cases.append("custom-verification")
            if spec and "assignments" in evidence["candidate"]:
                entries = panel.locator("dt[data-item]").evaluate_all("""rows => rows.map(row => [
                    row.dataset.item, row.textContent, row.nextElementSibling.dataset.destination,
                    row.nextElementSibling.textContent])""")
                assigned = {}
                for key, name, target, label in entries:
                    assert key not in assigned and name == objects[key]["name"] and label == objects[target]["name"]
                    assigned[key] = target
                assert assigned == evidence["candidate"]["assignments"], "展示的分配与核验记录不符"
                observed["assignments"] = assigned
        decision = snapshot.get("shelter_decision") if kind == "shelter-allocation" else None
        if kind == "resource-dispatch":
            observed = dispatch_check(block, objects, snapshot, cases)
        elif kind not in CHECKS:
            cases += workspace_check(block, objects, spec)
        elif decision:
            observed = allocation_check(block, objects, snapshot.get("links") or [], decision,
                                        (evidence or {}).get("custom"))
        else:
            observed = CHECKS[kind](block, objects, snapshot.get("links") or []) or {}
        if comparison := snapshot.get("case_comparison"):
            page.locator('[data-control="comparison"]').click()
            expect(block.locator(".op-verdict-text")).to_have_text(comparison["decision"]["rationale"])
            for offer in comparison["plans"]:
                card = block.locator('[data-offer="'+offer["id"]+'"]')
                expect(card).to_be_visible()
                expect(card.locator("h2")).to_have_text(offer["title"])
                expect(card).to_contain_text(offer["proposer"])
            if comparison["votes"]:
                expect(block.locator(".op-vote")).to_have_text(" ∶ ".join(
                    str(comparison["votes"][p["id"]]) for p in comparison["plans"]))
            cases.append("proposal-comparison")
        if charts := snapshot.get("analysis_charts"):
            page.locator('[data-control="analysis"]').click()
            for chart in charts:
                panel = block.locator('.op-chart[data-axis="'+chart["axis"]+'"]')
                expect(panel.locator("h2")).to_have_text(chart["title"])
                buttons = panel.locator(".op-chart-button")
                actual = buttons.evaluate_all("""nodes=>nodes.map(b=>[b.querySelector("span").textContent,
                    Number(b.querySelector("b").textContent.replaceAll(",",""))])""")
                assert actual == [[r["label"],r["value"]] for r in chart["rows"]], "专题分析与核算数据不一致"
                buttons.last.click()
                ids = block.locator("[data-member]").evaluate_all("nodes=>nodes.map(n=>n.dataset.member)")
                assert ids == chart["rows"][-1]["ids"] and set(ids) <= set(objects), "图表下钻明细不正确"
            cases.append("designer-charts")
        views = verify_app_views(page)
        if views:
            cases.append("app-view-navigation")
        page.get_by_role("button", name="原始记录", exact=True).click()
        records = None
        if contract := snapshot.get("record_view"):
            try:
                records = verify_records(page, objects, contract)
            except PageProblem:
                raise
            except (AssertionError, ValueError, PlaywrightError) as exc:
                raise PageProblem("implementation", "records:" + str(exc)[:80], exc) from exc
            cases.append("record-membership")
        elif objects:
            record = page.locator('#result-list [data-test="result"]').first
            expect(record).to_be_visible()
            assert record.get_attribute("data-id") in objects, "记录应来自已发布的本体快照"
            record.click()
            expect(page.locator("#result-detail")).not_to_be_empty()
        if errors:
            raise PageProblem("implementation", "script:" + errors[0][:100], errors[0])
        browser.close()
    return {"ok": True, "scene":scene["id"], "capability":kind, "objects_checked":len(objects),
            **({"app_views":views} if views else {}),
            "observed": observed, **({"record_browser":records} if records else {}),
            **({"verified_decision":decision["id"],"assigned_people":decision["served"]} if decision else {}),
            "domain_checks":[kind, *cases, "record-details"], "browser":"offline Chromium"}


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("workspace", type=Path)
    args = parser.parse_args()
    try:
        print(json.dumps(run(args.workspace), ensure_ascii=False))
    except PageProblem as exc:
        print(json.dumps({"ok":False, "error":str(exc), "repair_target":exc.target,
                          "failure_code":exc.code}, ensure_ascii=False))
        raise SystemExit(1)
    except Exception as exc:
        print(json.dumps({"ok":False, "error":str(exc)}, ensure_ascii=False))
        raise SystemExit(1)
