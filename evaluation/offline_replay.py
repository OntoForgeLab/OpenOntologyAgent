"""No-script, offline reading of the same selected and verified run events."""

from collections import Counter, defaultdict
from datetime import datetime
from html import escape


def h(value):
    return escape(str(value))


def stamp(item):
    value = item.get("created_at")
    if not isinstance(value, str):
        return None
    try:
        parsed = datetime.fromisoformat(value)
        return parsed if parsed.tzinfo is not None else None
    except ValueError:
        return None


def span(first, last):
    if first is None or last is None:
        return 0
    return max(0, (last - first).total_seconds())


def seconds(duration):
    if duration <= 0:
        return "—"
    if duration < .1:
        return "< 0.1 秒"
    return f"{duration:.1f} 秒"


def clip(value, size):
    raw = str(value)
    return h(raw[:size]) + ("…" if len(raw) > size else "")


def attempt_ranges(events):
    ranges = []
    start = None
    for event in events:
        if event["type"] == "task_started":
            start = stamp(event)
        elif start and event["type"] in ("task_failed", "task_completed"):
            ranges.append((start, stamp(event), event["type"] == "task_failed"))
            start = None
    return ranges


def stages(tasks, by_task, names, team, start, elapsed):
    out = []
    for i, task in enumerate(tasks, 1):
        key = task["task_id"]
        events = by_task[key]
        agent = team.get(task["agent_id"], task["agent_id"])
        requests = [e for e in events if e["type"] == "model_request"]
        tools = Counter(e["payload"].get("tool") for e in events if e["type"] == "mcp_call")
        tools_text = "、".join(f"{tool} × {n}" for tool, n in tools.items())
        deps = "、".join(names[k] for k in task["depends_on"]) or "提交需求"
        spans = attempt_ranges(events)
        bars = ""
        for first, last, failed in spans:
            if elapsed:
                x = min(100, span(start, first)*100/elapsed)
                width = min(100-x, span(first,last)*100/elapsed)
                bars += (f'<i class="{"repair" if failed else "passed"}" '
                         f'style="left:{x:.4f}%;width:{width:.4f}%"></i>')
        duration = seconds(sum(span(a,b) for a,b,_ in spans))
        lines = [f"前置依赖　{deps}", f'交付类型　{task.get("output_schema", key)}']
        if tools:
            lines.append("MCP 调用　" + tools_text)
        if spans:
            lines.append(f"共 {len(spans)} 次尝试 · 失败 {sum(bad for _,_,bad in spans)} 次")
        excerpts = ""
        if requests:
            first = requests[0]
            body = first["payload"].get("body") or {}
            messages = body.get("messages") or []
            # Do not inline full payloads, object snapshots, or model configuration.
            system = next((m.get("content") for m in messages if m.get("role")=="system"), "")
            user = next((m.get("content") for m in messages if m.get("role")=="user"), "")
            if isinstance(system,str) and isinstance(user,str) and (system or user):
                excerpts = (f'<p><b>首次模型请求节选 · #{h(first["seq"])}</b></p>'
                            f'<pre>{clip(system,360)}\n{clip(user,360)}</pre>')
        else:
            lines.append("该任务没有模型请求")
        notes = "".join("<p>"+h(line)+"</p>" for line in lines)
        out.append(f"""<details class="step">
          <summary><span class="idx">{i:02d}</span>
            <span class="label">{h(names[key])}<small>{h(agent)}</small></span>
            <span class="rail" aria-hidden="true">{bars}</span>
            <span class="elapsed">{h(duration)}</span>
            <span class="calls">{len(requests)} 次模型 · {sum(tools.values())} 次工具</span></summary>
          <div class="step-detail">{notes}{excerpts}</div>
        </details>""")
    return "".join(out)


def creation_panel(case, snapshot, artifacts):
    proof = case.get("developer_module")
    developer = artifacts.get("implementation")
    if not proof or not developer:
        return ""
    filename = proof["file"]
    code = developer["content"]["source_files"][filename]
    charts = "、".join(h(c["title"]) for c in snapshot.get("analysis_charts", []))
    selection = (f'<p><b>架构 Agent</b>　选定分组、指标、图形与排序。平台按快照汇总并绘制{charts}。</p>'
                 if charts else "")
    return f"""<section class="authorship"><h3>这份应用由谁完成</h3>
      {selection}
      <p><b>开发 Agent</b>　编写原始记录的展示、筛选与明细交互。模型响应事件 #{h(proof['model_event'])}，
        工具写入结果 #{h(proof['patch_event'])}。下方为最终提交的文件内容，已与应用源码包逐字节核对。</p>
      <p><b>平台组件</b>　提供业务视图、试算、证据查询和页面框架。场景快照提供数据与配置。</p>
      <details class="module"><summary>查看开发产物　{h(filename)}</summary>
        <p>SHA-256　{h(proof['sha256'])}</p><pre><code>{h(code)}</code></pre>
      </details></section>"""


def decision_panel(case, replay, snapshot, mode, team, names):
    comparison = snapshot.get("case_comparison") or {}
    decision = comparison.get("decision") or {}
    options = comparison.get("plans") or []
    proposals = []
    labels = {}
    for option in options:
        title = option.get("title") or option["id"]
        labels[option["id"]] = title
        reference = option.get("assignment_ref")
        label = f"引用当轮可行名单 {reference}" if reference else (
            "自拟去向" if option.get("assignments") else "专家提案")
        metrics = "".join(f"<div><dt>{h(k)}</dt><dd>{h(v)}</dd></div>"
                          for k,v in (option.get("verified") or {}).items() if isinstance(v,(int,float,str)))
        heading = h(option.get("proposer", "")) + " · " + h(label)
        proposals.append(f"""<div class="proposal"><small>{heading}</small><h3>{h(title)}</h3>
          <p>{h(option.get("objective",""))}</p><p>{h(option.get("rationale",""))}</p>
          <dl>{metrics}</dl><p>取舍　{h(option.get("risk",""))}</p></div>""")
    artifacts = {}
    for a in sorted(replay["artifacts"], key=lambda a: a["version"]):
        if "public" in a.get("visibility", []):
            artifacts[a["artifact_id"]] = a
    report = artifacts.get("TestReport",{}).get("content",{})
    data = report.get("record_browser") or {}
    summary = ""
    if data:
        summary = (f'<p>原始记录 · {h(data["object_type"])}　全量 {len(data["ids"])} 条'
                   f' · 核验筛选 {len(data["filtered_ids"])} 条 · 还原与明细通过</p>')
    votes = ""
    if decision.get("operator") == "agent-vote":
        for key, item in artifacts.items():
            if key.endswith("_vote") and item["content"].get("preferred") in labels:
                content = item["content"]
                voter = team.get(item["producer"], names.get(key, key))
                votes += (f'<p><b>{h(voter)} → {h(labels[content["preferred"]])}</b>'
                          f'　{h(content.get("reason",""))}</p>')
    preferred = decision.get("option_id")
    adopted = labels.get(preferred, "")
    if preferred == "manual_plan":
        adopted = "调整自" + labels.get(decision.get("based_on"), "原提案")
    final = f" · {h(adopted)}" if adopted else ""
    values = (snapshot.get("verified_delivery") or {}).get("candidate", {}).get("verified") or {}
    result = "　·　".join(f"{h(k)} {h(v)}" for k, v in values.items() if type(v) in (int, float))
    if result:
        result = f'<p class="actual"><b>交付核算</b>　{result}</p>'
    return (f'<div class="verdict"><h3>{h(mode)}{final}</h3>'
            f'<p>{h(decision.get("rationale",""))}</p>{votes}{result}</div>'
            + ('<div class="proposals">'+"".join(proposals)+"</div>" if proposals else "")
            + creation_panel(case, snapshot, artifacts)
            + '<h3>交付核对</h3>' + summary
            + '<p>浏览器验收　'+h(" · ".join(report.get("domain_checks") or []) or "详见验收文件")+'</p>')


EVENTS = {
    "run_created":"创建运行", "run_completed":"完成交付", "run_paused":"暂停运行", "run_resumed":"恢复运行",
    "run_interrupted":"运行中断", "run_cancelled":"取消运行", "task_started":"开始任务", "task_completed":"完成任务", "task_failed":"任务失败", "task_cancelled":"取消任务",
    "model_request":"模型请求", "model_response":"模型响应", "model_fallback":"模型自动降级", "mcp_call":"工具请求", "mcp_result":"工具结果",
    "plan_created":"生成任务图", "plan_refined":"调整任务图", "function_prepared":"本体核算",
    "a2a_status_sync":"A2A 状态", "a2a_message":"A2A 消息", "artifact_created":"保存产物",
    "offers_assessed":"评估提案", "conflict_detected":"识别分歧", "conflict_decided":"确定方案",
    "vote_routing":"选择表决流程", "delivery_verified":"最终核验", "repair_scheduled":"安排返工",
}


def event_table(events, team, names, start):
    lines = []
    for e in events:
        typ, p = e["type"], e["payload"]
        key = p.get("task_id", "")
        context = names.get(key,key)
        actor = team.get(e["actor"], e["actor"])
        label = EVENTS.get(typ, typ)
        detail = ""
        if typ.startswith("mcp_"):
            detail = p.get("tool", "")
            if typ == "mcp_result":
                detail += " · " + ("通过" if p.get("ok") else "失败")
        elif typ == "artifact_created":
            detail = f'{p.get("artifact_id","")} · v{p.get("version","")}'
        elif typ.startswith("model_"):
            detail = p.get("output_schema", "")
            if typ == "model_response":
                detail += " · HTTP " + str(p.get("http_status","—"))
        elif typ == "a2a_message":
            label = "A2A 派发" if p.get("direction")=="request" else "A2A 交回"
            detail = p.get("state","")
        elif typ == "a2a_status_sync":
            detail = p.get("state", "")
        elif typ in ("function_prepared", "delivery_verified"):
            detail = (p.get("function") or {}).get("code", "")
        else:
            detail = p.get("rationale") or p.get("reason") or p.get("title") or p.get("error") or ""
        desc = " · ".join(str(v) for v in (context, detail) if v)
        when = f'{span(start,stamp(e)):.1f} s' if start and stamp(e) else "—"
        lines.append(f'<tr><td>#{h(e["seq"])}</td><td>{when}</td><td>{h(actor)}</td>'
                     f'<td>{h(label)}</td><td>{clip(desc,180)}</td></tr>')
    return "".join(lines)

def trace_id(case):
    return "replay-" + case["run_id"]


def sample_answer(sample, first):
    attempts = sample["attempts"]
    responses = [a["answer"] for a in attempts if "answer" in a]
    answer = responses[-1] if responses else {}
    labels = []
    for attempt in attempts:
        if attempt["status"] == 200:
            labels.append("返回解读" if attempt["answer"]["reply"] else "仅有清单")
        else:
            labels.append("HTTP " + str(attempt["status"]))
    result = h(answer.get("reply") or "本次未取得通过引用核对的模型解读。")
    meta = " → ".join(labels)
    if answer:
        meta += f'　·　接口模型名 {answer["model_name"]}　·　配置 v{answer["model_version"]}'
    if table := answer.get("table"):
        rows = "".join(f'<li><b>{h(t["label"])}</b>　{h(t["value"])}<small>{h(t["note"])}</small></li>'
                       for t in table["rows"])
        result += (f'<div class="sample-table"><b>本体核对 · {h(table["title"])}</b>　{h(table["summary"])}'
                   f'<ol>{rows}</ol></div>')
    if evidence := answer.get("evidence"):
        facts = "".join(f'<p><b>{h(f["id"])}　{h(f["title"])}</b><br>{h(f["detail"])}</p>' for f in evidence)
        result += f'<details class="citations"><summary>查看 {len(evidence)} 条依据</summary>{facts}</details>'
    return f"""<details class="sample" {"open" if first else ""}>
      <summary>{h(sample["question"])}</summary><small>{h(meta)}</small>
      <div>{result}</div></details>"""


def question_panel(uid, snapshot, questions):
    if not questions:
        return ""
    markup = []
    for i, role in enumerate(snapshot["scene"]["delivery"]["experience"]["roles"]):
        samples = [s for s in questions["samples"] if s["role_id"] == role["id"]]
        if not samples:
            continue
        control = h(f"{uid}-role-{i}")
        answers = "".join(sample_answer(s, j == 0) for j, s in enumerate(samples))
        markup.append(f"""<input type="radio" name="{h(uid)}-roles" id="{control}" {"checked" if not markup else ""}>
          <label for="{control}">{h(role["name"])}</label>
          <div class="role-answers"><p>{h(role["focus"])}</p>{answers}</div>""")
    return f"""<div class="questions-pane"><div class="title"><h2>交付后的角色问答</h2>
      <a href="application-questions.json" download>下载问答记录</a></div>
      <p>以下是针对原始交付方案的独立提问实录。模型解读可按引用复核，清单由本体计算。离线试算不会改变记录，实时提问请使用在线工作台。</p>
      <div class="sample-roles">{"".join(markup)}</div></div>"""


def trace_reader(case, title, base, replay, snapshot, mode, theme, questions=None):
    run, events = replay["run"], replay["events"]
    team = {row["id"]:row["name"] for row in (run.get("team_snapshot") or {}).get("agents",[])}
    tasks = run["plan"]["tasks"]
    names = {task["task_id"]:task.get("name", task["task_id"]) for task in tasks}
    by_task = defaultdict(list)
    for e in events:
        if key := e["payload"].get("task_id"):
            by_task[key].append(e)
    start = stamp(run) or stamp(events[0])
    elapsed = span(start, stamp(events[-1]))
    metrics = run["metrics"]
    tabs = [("work","任务时间线"), ("decision","提案与验收")]
    if questions:
        tabs.append(("questions","问答实录"))
    tabs.append(("log",f"全部事件 · {len(events)}"))
    uid = trace_id(case)
    links = "".join(f'<input name="{h(uid)}" id="{h(uid)}-{k}" class="pick-{k}" type="radio" '
                    f'{"checked" if not i else ""}><label for="{h(uid)}-{k}">{label}</label>'
                    for i, (k,label) in enumerate(tabs))
    wait = metrics.get("decision_wait_ms",0)
    waiting = f'，含等待决定 {seconds(wait/1000)}' if wait else ""
    counters = [("总耗时", seconds(elapsed)), ("参与成员", metrics.get("agent_participation", len({t["agent_id"] for t in tasks}))),
                ("A2A 派发", case["a2a_requests"]), ("MCP 调用",metrics["mcp_calls"]),
                ("模型请求",case["model_requests"]), ("自动返工",metrics.get("repair_count","—"))]
    stats = "".join(f'<div><small>{h(k)}</small><b>{h(v)}</b></div>' for k,v in counters)
    return f"""<main class="trace {h(theme)}" id="{h(uid)}">
      <div class="top">
        <a href="#cases">← 返回导览</a><span>离线回放　<small>{h(case["run_id"])}</small></span>
        <div class="trace-links"><a href="{base}replay.json" download>下载回放 JSON</a>
        <a href="{base}index.html">打开应用 ↗</a></div>
      </div>
      <h1>{h(title)}</h1><div class="trace-sub"><em>{h(mode)}</em>
      <details><summary>查看原始需求</summary><p>{h(run.get("requirement",""))}</p></details></div>
      <div class="trace-stats">{stats}</div>
      <section class="reader">{links}
        <div class="work-pane"><h2>协作与交付</h2>
          <p>按任务图排列，横轴从运行开始至完成{h(waiting)}。条带重叠表示任务并行，橙色表示未通过的尝试。展开任务查看依赖、工具及模型输入节选。</p>
          <div class="schedule">{stages(tasks, by_task, names, team, start, elapsed)}</div>
        </div>
        <div class="decision-pane">{decision_panel(case, replay, snapshot, mode, team, names)}
          <p><a href="{base}test-report.json">验收记录</a>　<a href="{base}source.zip" download>应用源码</a>　
          <a href="{base}run-manifest.json">交付清单</a></p></div>
        {question_panel(uid, snapshot, questions)}
        <div class="log-pane"><h2>事件顺序</h2><p>按原始序号列出，时间为自开始经过的秒数。完整请求、返回与关联编号见回放 JSON。</p>
          <div class="table"><table><thead><tr><th>序号</th><th>经过</th><th>参与者</th><th>事件</th><th>任务与摘要</th></tr></thead>
          <tbody>{event_table(events,team,names,start)}</tbody></table></div>
        </div>
      </section><footer><a href="#cases">← 返回导览</a><small>运行指纹　{h(str(case.get("runtime_sha256") or "无")[:16])}</small></footer>
    </main>"""


STYLE = """
.trace{display:none;overflow-wrap:anywhere;--dark:#193456}
.trace.teal{--ink:#07695c;--tint:#e5f6f1;--dark:#133947}
.trace.amber{--dark:#353047}.trace.indigo{--dark:#282652}
.trace.plain{--ink:#275183;--tint:#ebf3ff}
.trace:target{display:block}.trace:target~#cases{display:none}
.trace-links,.trace-sub{display:flex;align-items:baseline;gap:18px}
.trace-sub{margin:10px 0 21px}.trace-sub>em{flex:none}.trace-sub p{margin-top:10px}
.trace-stats{display:grid;grid-template-columns:repeat(6,1fr);background:var(--dark);border-radius:14px;padding:22px 0;color:white}
.trace-stats>div{display:grid;gap:1px;padding-left:clamp(14px,2.4vw,34px)}
.trace-stats>div+div{border-left:1px solid #ffffff30}
.trace-stats b{font-size:clamp(16px,2vw,26px);font-weight:610;font-variant-numeric:tabular-nums}.trace-stats small{color:#cfdef1}
.reader{padding:0 23px 23px}.reader h2{font-size:19px}
.reader>input{position:absolute;opacity:0;width:1px;height:1px;pointer-events:none}
.reader>label{display:inline-block;padding:15px 7px 12px;margin-right:18px;cursor:pointer;font-weight:550;color:#51647f;border-bottom:3px solid transparent}
.reader>input:focus-visible+label,.reader summary:focus-visible{outline:2px solid #1f69ee;outline-offset:-2px}
.reader>input:checked+label{color:var(--ink);border-color:var(--ink)}
.reader>div{display:none;border-top:1px solid #d9e2ec;padding-top:20px}
.pick-work:checked~.work-pane,.pick-decision:checked~.decision-pane,.pick-log:checked~.log-pane,.pick-questions:checked~.questions-pane{display:block}
.sample-roles{display:flex;align-items:center;flex-wrap:wrap;gap:8px;margin-top:15px}
.sample-roles>input{position:absolute;opacity:0;width:1px;height:1px;pointer-events:none}
.sample-roles>label{border-radius:8px;background:#eef3f9;cursor:pointer;padding:8px 16px;font-size:14px}
.sample-roles>input:focus-visible+label{outline:2px solid var(--ink);outline-offset:2px}
.sample-roles>input:checked+label{background:var(--ink);color:white}
.role-answers{flex:1 0 100%;min-width:0;order:1;display:none}
.sample-roles>input:checked+label+.role-answers{display:block}
.sample{margin-top:13px;border:1px solid #dce6f0;border-radius:10px;padding:16px}
.sample>summary{font-size:16px}.sample>small{display:block;margin-top:6px}
.sample>div{margin-top:12px;line-height:1.86}.citations{margin-top:14px}
.sample-table{background:var(--tint);color:var(--ink);border-radius:8px;margin-top:12px;padding:14px}
.sample-table ol{margin:5px 0 0;color:var(--dark);max-height:42vh;overflow:auto}
.sample-table li{padding-left:3px}.sample-table li small{font-size:12px}
.schedule{margin-top:17px}
.step{border-top:1px solid #e6ebf2}.step>summary::-webkit-details-marker{display:none}
.step>summary{list-style:none;display:grid;grid-template-columns:36px minmax(180px,25%) 1fr 78px 145px;align-items:center;gap:14px;padding:10px 8px;line-height:1.43;color:#183451}
.step>summary:hover,.step[open] summary{background:#f5f8fd}.step[open] summary .idx{background:var(--ink);color:#fff}
.idx{display:block;text-align:center;padding:5px 0;font-size:12px;background:var(--tint);color:var(--ink);border-radius:8px}
.label small{display:block;margin-top:2px;font-weight:400}.label:before{display:inline-block;content:"▸";margin-right:6px;color:var(--ink)}
.step[open] .label:before{content:"▾"}.elapsed,.calls{text-align:right;font-weight:450;font-size:13px;font-variant-numeric:tabular-nums}
.calls{color:#556c86}.rail{position:relative;background:#edf2f8;border-radius:7px;overflow:hidden;height:13px}
.rail i{display:block;position:absolute;min-width:3px;height:100%;border-radius:4px;background:var(--ink)}
.rail i.repair{background:#d67726}.step-detail{padding:10px 14px 16px 58px;background:#f5f8fd}
.reader pre{background:#193550;color:#ebf4fc;border-radius:9px;padding:12px;white-space:pre-wrap;overflow-wrap:anywhere;font:13px/1.6 ui-monospace,monospace}
.verdict .actual{border-top:1px solid currentColor;margin-top:14px;padding-top:12px}
.authorship{margin:15px 0 23px;background:#f5f8fd;padding:17px 20px;border-radius:10px}
.module{overflow-wrap:anywhere}.module pre{max-height:55vh;overflow:auto}.module summary{color:var(--ink)}
.verdict{padding:18px 20px;background:var(--tint);border-radius:10px;color:var(--ink)}
.verdict p{color:var(--dark)}.proposals{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:18px;margin:18px 0}
.proposal{border:1px solid #dde6ee;border-radius:11px;padding:19px}.proposal small{color:var(--ink)}.proposal h3{margin-top:7px}
.proposal dl{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:7px 25px}
.proposal dl div{display:flex;justify-content:space-between;gap:8px;border-bottom:1px solid #eef1f5;padding:4px 0}
.proposal dd{margin:0;font-weight:600}.proposal dt{color:#5a6e83;font-size:13px}
.log-pane .table{max-height:62vh}.log-pane thead{position:sticky;top:0}
.log-pane td:last-child{min-width:215px;white-space:normal}.log-pane td{font-size:13px}
@media(max-width:820px){
  .trace-stats{grid-template-columns:repeat(3,1fr);gap:15px 0;padding:16px 0}.trace-stats>div:nth-child(4){border:0}
  .step>summary{grid-template-columns:32px 1fr 70px;gap:7px 10px}
  .step .rail{grid-column:2/4;height:9px}.elapsed{grid-row:1;grid-column:3}
  .step .calls{grid-column:2/4;text-align:left;font-size:12px}.step-detail{padding:10px}
  .proposals{grid-template-columns:1fr}.reader{padding:0 12px 15px}
  .reader>label{font-size:13px;padding:13px 3px 10px;margin-right:8px}
  .trace .top{font-size:13px;gap:10px}.trace h1{margin-top:18px}.trace-sub{gap:9px}
}
@media(max-width:450px){
  .proposal dl{grid-template-columns:1fr}.trace-stats>div{padding-left:12px}
  .reader>label{font-size:12px;margin-right:4px}.reader>div{padding-top:12px}
  .reader:has(.pick-questions)>label{width:50%;text-align:center;margin:0}
  .sample-roles>label{padding:6px 8px;font-size:12px}
  .sample{padding:12px}.sample>summary{font-size:14px}
}
"""
