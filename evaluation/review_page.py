"""Build a script-free, offline entry point from independently verified cases."""

import argparse
from html import escape
import json
from math import isfinite
from pathlib import Path

from offline_replay import STYLE, trace_id, trace_reader
from release_questions import FILE as QUESTIONS, check_capture
from verify_delivery import public_text, read_verified_cases, read_zip


METHOD = {"delegated":"受托裁决", "local-user":"人工裁决", "automated-test":"测试裁决",
          "model-review":"评审推荐", "agent-vote":"专家表决", "consensus":"专家共识", "single":"单案核验"}


def h(value):
    return escape(str(value))


def number(value):
    if type(value) not in (int, float) or not isfinite(value) or abs(value)>10000000:
        raise ValueError("无效的图表数值")
    return value


def drawing(network, plan, snapshot, candidate_ids):
    """A small visual index of actual flows. Never interpolate user text in SVG markup."""
    paths = []
    if network:
        sites = {**network["origins"], **network["hubs"]}
        positions = {k: (number(v["x"])*.18+8, number(v["y"])*.15+3) for k,v in sites.items()}
        flows = {}
        for key, hub in plan["assignments"].items():
            job = network["jobs"][key]
            pair = job["origin"], hub
            flows[pair] = flows.get(pair, 0) + number(job["qty"])
        for (source, dest), count in sorted(flows.items()):
            x,y = positions[source]
            a,b = positions[dest]
            paths.append(f'<path d="M{x} {y} Q{(x+a)/2+8} {(y+b)/2-12} {a} {b}" stroke-width="{min(4,count**.5)}"/>')
        for k,(x,y) in positions.items():
            if k in network["hubs"]:
                paths.append(f'<rect x="{x-3}" y="{y-3}" width="6" height="6" rx="1" fill="currentColor"/>')
            else:
                paths.append(f'<circle cx="{x}" cy="{y}" r="3" fill="#bfdcff"/>')
    elif candidate_ids:
        links = snapshot.get("links", [])
        subjects = {edge["target"] for edge in links if edge["type"] == "subject"}
        products = {edge["target"]: set() for edge in links
                    if edge["type"] == "downstream" and edge["source"] in subjects}
        for edge in links:
            if (edge["type"] == "operates" and edge["source"] in candidate_ids
                    and edge["target"] in products):
                products[edge["target"]].add(edge["source"])
        values = sorted(map(len, products.values()),reverse=True)[:8]
        peak = max(values, default=0) or 1
        for i, value in enumerate(values):
            y = 10+i*90/max(1,len(values)-1)
            paths.append(f'<path d="M29 55 C69 55 65 {y} 104 {y}" stroke-width="{2+value*5/peak}"/>')
            paths.append(f'<rect x="102" y="{y-3}" width="{value*82/peak}" height="6" rx="3" fill="currentColor"/>')
        paths.append('<circle cx="28" cy="55" r="10" fill="#d5e4ff"/>')
    return '<svg aria-hidden="true" viewBox="0 0 200 110" stroke="currentColor" fill="none">' + ''.join(paths) + '</svg>'


def application(case, snapshot, replay, questions=None):
    scene = snapshot["scene"]
    experience = scene.get("delivery", {}).get("experience", {})
    theme = experience.get("theme")
    theme = theme if theme in ("teal","amber","indigo") else "plain"
    run = replay["run"]
    decision = snapshot.get("case_comparison", {}).get("decision", {})
    mode = METHOD.get(decision.get("operator"), "运行完成")
    if decision.get("operator") == "local-user" and (decision.get("rationale") or "").startswith("自动化验收"):
        mode = "脚本裁决"
    proof = snapshot.get("verified_delivery", {})
    plan, graph = proof.get("candidate", {}), proof.get("network")
    report = next((a["content"] for a in reversed(replay["artifacts"]) if a["artifact_id"]=="TestReport"),{})
    candidates = set(report.get("observed",{}).get("candidate_ids", [])) if scene.get("kind")=="supply-impact" else set()
    title = scene.get("name") or case["scene_id"]
    requirement = run.get("requirement","")
    if graph:
        policy = scene["delivery"]["dispatch"]
        total = sum(j["qty"] for j in graph["jobs"].values())
        headline = f'{plan["served"]} / {total} {policy["unit"]}'
        label = "已分配"
        hint = f'先对照提案，再模拟停用{policy["destination"]}，观察待分配名单和费用变化。'
        if decision.get("operator") == "agent-vote":
            hint = f'查看三位专家的投票依据，再中断线路或收紧预算，追踪每个{policy["item"]}的去向。'
        elif decision.get("option_id") == "manual_plan":
            hint = f'把两份提案放回图上，核对裁决改动。模拟停用{policy["destination"]}，查看改派及等待名单。'
    elif candidates:
        label,headline = "去重候选",f"{len(candidates)} 家"
        hint = "点选下游产品，追溯跨产品经营的企业，再调整涨幅与原料占比试算成本。"
    else:
        label,headline = "运行记录", f'{case["events"]} 条'
        hint = "查看应用中的原始记录和业务依据。"
    base = case["scene_id"]+'/'+case["run_id"]+'/'
    decisions = ""
    if decision:
        decisions = '<h4>'+h(mode)+'依据</h4><p>'+h(decision.get("rationale", ""))+'</p>'
    agents = {a["id"]:a["name"] for a in (run.get("team_snapshot") or {}).get("agents",[])}
    tasks = run["plan"]["tasks"]
    names = {t["task_id"]:t.get("name",t["task_id"]) for t in tasks}
    body = ""
    for task in tasks:
        agent = task["agent_id"]
        dependencies = "、".join(names[k] for k in task["depends_on"]) or "任务入口"
        body += (f'<li><b>{h(names[task["task_id"]])}</b> · {h(agents.get(agent,agent))}'
                 f'<small>依赖 / {h(dependencies)}</small></li>')
    reader = trace_reader(case, title, base, replay, snapshot, mode, theme, questions)
    return {"theme":theme,"scene":case["scene_id"],"title":title,"reader":reader,"html":f"""
    <article class="{theme}">
      <header><span>{h(label)}</span><strong>{h(headline)}</strong>
        {drawing(graph,plan,snapshot,candidates)}</header>
      <div class="body">
        <div class="title"><h3>{h(title)}</h3><em>{h(mode)}</em></div>
        <p class="hint">{h(hint)}</p>
        <div class="stats"><div><b>{case["a2a_requests"]}</b>A2A 派发</div>
          <div><b>{run["metrics"]["mcp_calls"]}</b>MCP 调用</div><div><b>{case["model_requests"]}</b>模型请求</div></div>
        <div class="actions"><a class="launch" href="{base}index.html">打开应用 ↗</a>
          <a href="#{h(trace_id(case))}">看回放</a><a href="{base}source.zip" download>源码</a>
          <a href="{base}test-report.json">验收</a></div>
        <details><summary>需求、裁决与任务依赖</summary>
          <h4>原始需求</h4><p>{h(requirement)}</p>{decisions}
          <h4>任务与前置依赖</h4><ol>{body}</ol>
          <p>{h(experience.get("caption",""))}</p>
        </details>
        <a class="run" href="{base}run-manifest.json">{h(case["run_id"])} · {case["events"]} 条事件</a>
      </div>
    </article>"""}



def review_page(root):
    """Render links relative to the scene/run tree, never to the local checkout."""
    if (root / "run-manifest.json").exists():
        raise ValueError("导览需要包含场景和运行目录的根目录")
    cases, snapshots, replays = {}, {}, {}
    for case, files in read_verified_cases(root):
        rid = case["run_id"]
        cases[rid] = case
        snapshots[rid] = json.loads(read_zip(files["source.zip"])["data/snapshot.json"])
        replays[rid] = json.loads(files["replay.json"])
    samples = {}
    questions = root / QUESTIONS
    if questions.is_symlink():
        raise ValueError("问答记录不允许符号链接")
    if questions.is_file():
        raw = questions.read_bytes()
        public_text(raw, QUESTIONS)
        report = json.loads(raw)
        check_capture(report, cases, snapshots)
        samples = report["cases"]
    cards = [application(case, snapshots[rid], replays[rid], samples.get(rid)) for rid, case in cases.items()]
    cards.sort(key=lambda c: (["teal", "amber", "indigo", "plain"].index(c["theme"]), c["scene"]))
    return HEAD + f"""
      {''.join(c["reader"] for c in cards)}
      <main id="cases">
        <div class="top"><span class="brand"><i></i>OpenOntologyAgent</span><small>离线应用与回放</small></div>
        <h1>从需求到应用</h1>
        <p class="intro">打开应用试算业务方案，或查看回放，追溯各角色的任务、判断与交付成果。</p>
        <div class="grid">{''.join(c["html"] for c in cards)}</div>
      </main></body></html>
    """


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path, help="Root containing scene/run directories")
    args = parser.parse_args()
    output = args.root / "index.html"
    content = review_page(args.root)
    with output.open("x", encoding="utf-8") as stream:
        stream.write(content)
    print(output)


HEAD = """<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'">
<title>OpenOntologyAgent · 离线导览</title>
<style>
*{box-sizing:border-box}body{margin:0;background:#f3f6fa;color:#14243b;font:15px/1.65 system-ui,"PingFang SC","Microsoft Yahei",sans-serif}
main{width:min(1210px,94%);margin:auto;padding:20px 0 35px}a{color:#234d8a;text-decoration:none}a:hover{text-decoration:underline}
.top,.brand,.title,.actions,.stats,footer{display:flex;align-items:center;gap:14px;flex-wrap:wrap}
.title,.top,.stats{justify-content:space-between}.top{padding:8px 0 18px;border-bottom:1px solid #dbe3ef}
.brand{font-size:20px;font-weight:720;gap:12px}.brand i{transform:rotate(45deg);width:23px;height:23px;background:#fff;border:6px double #2051e5;border-radius:5px;margin-left:3px}
small,p,.run{color:#536781}h1,h2,h3,h4,p{margin:0}h1{font-size:clamp(25px,3vw,35px);margin:31px 0 5px;letter-spacing:-.035em}
h2{font-size:21px}h3{font-size:18px;line-height:1.5}h4{font-size:14px;margin-top:14px}.intro{margin-bottom:25px}
.grid{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));align-items:start;gap:18px}
article,section{border:1px solid #dde6ef;background:#fff;border-radius:15px;overflow:hidden;box-shadow:0 3px 8px #13325805}
article{--glow:#5dedce;--ink:#07695c;--tint:#e5f6f1;--sky:#133947}
.amber{--glow:#ffc875;--ink:#955211;--tint:#fff4e4;--sky:#353047}
.indigo{--glow:#b8beff;--ink:#4a479f;--tint:#efeefe;--sky:#282652}
header{isolation:isolate;overflow:hidden;position:relative;color:#e0ecff;padding:24px 21px;background:linear-gradient(108deg,#102238,var(--sky));font-size:13px}
header:before{content:"";position:absolute;inset:0;z-index:-1;background:linear-gradient(90deg,#c7eaff0d 1px,transparent 1px),linear-gradient(#c7eaff0d 1px,transparent 1px);background-size:24px 24px}
strong{display:block;font-size:clamp(24px,2vw,30px);font-weight:650;color:white;font-variant-numeric:tabular-nums}
svg{color:var(--glow);width:52%;max-height:108px;position:absolute;right:0;top:50%;transform:translateY(-50%);z-index:-1}
.body{padding:19px 21px;overflow-wrap:anywhere}.title{gap:6px}.hint{font-size:14px;min-height:3.5em;margin:9px 0 15px}
em{color:var(--ink);background:var(--tint);padding:2px 8px;border-radius:5px;font-size:12px;font-style:normal}
.stats{padding:12px 0;border-block:1px solid #e6edf5;color:#5d7087;font-size:12px}.stats b{display:block;color:#142d4b;font-size:19px}
.actions{margin:19px 0 15px;font-size:14px}.launch{padding:8px 12px;color:white;background:#173358;border-radius:8px;margin-right:auto}
summary{cursor:pointer;color:var(--ink);font-size:14px;font-weight:570}details p,li{font-size:13px}ol{padding-left:21px}li{margin:8px 0}li small{display:block}
.run{display:block;margin-top:11px;font-size:12px;font-variant-numeric:tabular-nums}
@media(max-width:1010px){.body{padding:16px}.actions{gap:9px}.hint{min-height:5em}.grid{gap:12px}}
@media(max-width:890px){.grid{grid-template-columns:1fr}.hint{min-height:0}svg{width:180px}.top{gap:8px}}
@media(max-width:370px){svg{width:45%}header{padding:18px 14px}.actions{font-size:13px}}
""" + STYLE + """</style></head><body>
"""


if __name__ == "__main__":
    main()
