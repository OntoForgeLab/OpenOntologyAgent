"""页面骨架由前端开发专家生成，失败时回退基线外壳而不是让任务失败。"""
import asyncio
from unittest.mock import AsyncMock
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.delivery_runtime import DeliveryRuntime, cdn_refs, shell_problem
from app.model_failover import RoleModelGateway
from app.prompt_trace import PromptRecorder

AGENT = {"id": "frontend", "name": "前端开发专家", "instructions": "设计页面骨架", "prompt_templates": {}}
INPUTS = {"requirement": "按下游产品查看候选企业", "design": {"design": "主从布局", "interactions": ["筛选", "下钻"]}}

SHELL = """<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>供应链影响</title>
<link rel="stylesheet" href="https://cdn.jsdelivr.net/npm/antd@5/reset.css">
<!-- APP_STYLES --></head><body>
<header class="page-header"><div class="brand"><h1 id="app-title"></h1><p id="app-description"></p></div>
<nav aria-label="页面导航"><a href="#records">记录</a><a href="#detail">明细</a></nav></header>
<section class="stat-strip" aria-label="概览"><div class="stat"><b>—</b><span>对象总数</span></div>
<div class="stat"><b>—</b><span>候选企业</span></div><div class="stat"><b>—</b><span>影响路径</span></div></section>
<section id="filter-bar" aria-label="筛选条件"></section>
<section id="summary" aria-live="polite"></section>
<div class="workspace"><section class="records"><h2>记录</h2><div id="result-list"></div></section>
<aside id="result-detail" aria-label="记录详情"></aside></div>
<!-- APP_SNAPSHOT --><!-- APP_SCRIPT --></body></html>"""

CSS = "body{margin:0;font-family:system-ui}" + ".page-header{padding:24px;border-bottom:1px solid #e6e8f0}" * 30


class FakeModel:
    def __init__(self, payload):
        self.payload = payload

    async def json(self, system, user, limit):
        if isinstance(self.payload, Exception):
            raise self.payload
        return self.payload


def deliver(payload):
    written = {}

    async def tool(name, **args):
        written[name] = args
        return {"files": sorted(args["files"])}

    runtime = DeliveryRuntime(None, None, None)
    result = asyncio.run(runtime.write_shell({}, "supply-impact", AGENT, INPUTS, tool, model=FakeModel(payload)))
    return result, written


def test_last_repair_uses_model_field_order_without_injecting_source():
    snapshot = {"record_view":{"object_type":"job"}, "objects":[
        {"type":"job", "properties":{"amount":1, "weight":2, "</script>":3}},
        {"type":"other", "properties":{"secret":True}}]}
    gateway = AsyncMock()
    gateway.json.return_value = {"fields":["weight","bogus",None,"weight","amount"]}
    tool = AsyncMock(return_value={"source_revision":"test"})
    result = asyncio.run(DeliveryRuntime.standard_records(None,INPUTS,snapshot,tool,gateway))
    assert result["degraded"] and result["field_order"] == ["weight","amount","</script>"]
    script = result["source_files"]["src/app.js"]
    assert "未包含自定义页签" in script
    assert "/* FIELD_ORDER */" not in script and "</script>" not in script
    assert "secret" not in gateway.json.call_args.args[1]
    tool.assert_awaited_once_with("repo_apply_patch",files=result["source_files"])


def test_generated_shell_replaces_the_baseline_layout():
    result, written = deliver({"index_html": SHELL, "styles_css": CSS})
    assert result["implementation"] == "model-generated shell"
    assert result["entry"] == "src/index.html"
    assert set(written["repo_apply_patch"]["files"]) == {"src/index.html", "src/styles.css"}
    assert result["cdn"] == ["cdn.jsdelivr.net"]


def test_shell_keeps_styles_and_layout_without_external_scripts():
    imports = """<link rel="modulepreload" href="https://unpkg.com/module.js">
<link href="https://unpkg.com/chart.js" rel="preload" as="script">
<script defer src="https://unpkg.com/chart.js"></script>
<SCRIPT SRC='https://unpkg.com/bootstrap.js'> </SCRIPT>"""
    result, written = deliver({"index_html": SHELL.replace("</head>", imports + "</head>"), "styles_css": CSS})
    assert result["implementation"] == "model-generated shell"
    assert result["cdn"] == ["cdn.jsdelivr.net"]
    html = written["repo_apply_patch"]["files"]["src/index.html"]
    assert "unpkg.com" not in html
    assert "reset.css" in html and html.count("<!-- APP_SCRIPT -->") == 1


def test_shell_cannot_register_the_record_list_as_an_extension():
    broken = SHELL.replace('id="result-list"', 'id="result-list" DATA-APP-VIEW="plan"')
    result, written = deliver({"index_html": broken, "styles_css": CSS})
    assert result["degraded"] and "data-app-view" in result["reason"]
    assert written == {}


def test_missing_anchor_falls_back_to_the_baseline():
    broken = SHELL.replace('id="result-detail"', 'id="detail"')
    result, written = deliver({"index_html": broken, "styles_css": CSS})
    assert result["degraded"] is True
    assert "result-detail" in result["reason"]
    assert written == {}


def test_inline_script_is_rejected_because_the_build_pins_hashes():
    broken = SHELL.replace("<!-- APP_SCRIPT -->", "<script>init()</script>\n<!-- APP_SCRIPT -->")
    result, written = deliver({"index_html": broken, "styles_css": CSS})
    assert result["degraded"] is True
    assert "内联脚本" in result["reason"]
    assert written == {}


def test_external_host_outside_the_allowlist_is_rejected():
    broken = SHELL.replace("cdn.jsdelivr.net", "example.invalid")
    result, _ = deliver({"index_html": broken, "styles_css": CSS})
    assert result["degraded"] is True
    assert "非白名单" in result["reason"]


def test_model_failure_keeps_the_task_alive():
    result, written = deliver(RuntimeError("gateway down"))
    assert result["degraded"] is True
    assert written == {}


def test_exhausted_model_chain_still_keeps_the_baseline_shell():
    class MissingProfiles:
        def resolve(self, model_id, version):
            raise KeyError(model_id)

    refs = [{"id":"primary", "version":1, "name":"主模型", "model_name":"model"},
            {"id":"backup", "version":1, "name":"备用", "model_name":"model"}]
    gateway = RoleModelGateway(MissingProfiles(), refs[0], refs[1:], recorder=PromptRecorder(None))

    async def tool(name, **args):
        raise AssertionError("全部模型失败时不应写入模型页面")

    runtime = DeliveryRuntime(None, None, None)
    result = asyncio.run(runtime.write_shell({}, "supply-impact", AGENT, INPUTS, tool, model=gateway))
    assert result["degraded"] is True
    assert "主模型及备用模型均不可用" in result["reason"]


def test_shell_problem_accepts_the_shipped_baseline():
    baseline = Path(__file__).resolve().parents[2] / "templates/static/src"
    assert shell_problem((baseline / "index.html").read_text("utf-8"),
                         (baseline / "styles.css").read_text("utf-8")) == ""


def test_cdn_refs_only_reports_allowed_hosts():
    assert cdn_refs("https://unpkg.com/x.js https://evil.test/y.js") == ["unpkg.com"]
