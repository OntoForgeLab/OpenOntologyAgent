"""Offline integrity and consistency checks. Never run scripts or JS from the submitted ZIP."""
import argparse
from collections import Counter
from hashlib import sha256
import io
import json
from pathlib import Path, PurePosixPath
import re
import stat
import sys
import zipfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from build_static import OVERFLOW_GUARD, VIEW_ASSETS, compose_views, render, shell_problem  # noqa: E402
from delivery_identity import runtime_sha256  # noqa: E402
from verify_binding import verify_scene_binding  # noqa: E402
from verify_discussion import check, verify_records  # noqa: E402


CASE_FILES = {"run-manifest.json", "index.html", "source.zip", "replay.json", "test-report.json"}
LEGACY_SOURCE_FILES = {
    "README.md", "src/index.html", "src/styles.css", "src/app.js", "data/snapshot.json", "tests/acceptance.json",
    "app-baseline/static/src/index.html", "app-baseline/static/src/evidence-workspace.css",
    "app-baseline/static/src/evidence-workspace.js", "scripts/build_static.py", "scripts/test_static.py",
}
SOURCE_FILES = LEGACY_SOURCE_FILES | {"app-baseline/static/src/" + name for name in VIEW_ASSETS}
HUMAN_EVENTS = {"conflict_decided", "offers_rejected", "recalculation_requested", "run_paused", "run_resumed",
                "run_cancelled", "task_cancelled", "model_request_approved", "task_redo_requested"}
PRIVATE = re.compile(
    rb'(?i)(?:\bBearer\s+[a-z0-9._~+/-]{8,}|\bsk-[a-z0-9_-]{16,}|-----BEGIN (?:[A-Z ]+ )?PRIVATE KEY-----|'
    rb'https?://[^\s/:"<>]+:[^\s/"<>]+@|/(?:Users|home|var/folders)/[^/\s]+/|'
    rb'["\'](?:api[_-]?key|sealed_key|authorization|password|access_token|x-agent-dispatch|cookie|'
    rb'model_config_encryption_key|demo_password|model_api_key)["\']\s*:\s*["\'][^"\']+)')
ID = re.compile(r"[a-zA-Z0-9_-]{1,128}")


def digest(data):
    return sha256(data).hexdigest()


def public_text(content, name):
    # Refuse rather than rewrite signed material. Error text never includes matched data.
    check(not PRIVATE.search(content.replace(b'\\"', b'"')), f"{name} 含疑似凭据或个人路径，请检查原始数据并重新导出")


def read_zip(data):
    with zipfile.ZipFile(io.BytesIO(data)) as source:
        entries = source.infolist()
        check(len(entries) <= 4096 and sum(i.file_size for i in entries) <= 160 * 1024**2, "压缩包内容超限")
        files = {}
        for entry in entries:
            name = entry.filename
            path = PurePosixPath(name)
            check(name == path.as_posix() and not path.is_absolute() and ".." not in path.parts
                  and not set(name) & {"\\", ":", "\x00"} and name not in files
                  and not entry.is_dir() and not stat.S_ISLNK(entry.external_attr >> 16), "非规范、重复或不安全的 ZIP 路径")
            files[name] = source.read(entry)
    return files


def read_case(folder):
    check(not any(p.is_symlink() for p in (folder, folder.parent, folder.parent.parent)), "交付目录不允许符号链接")
    check(not any((folder / n).is_symlink() for n in CASE_FILES), "交付文件不允许符号链接")
    return {name: (folder / name).read_bytes() for name in CASE_FILES}


def rebuild(archive, platform=None):
    files = read_zip(archive)
    packaged_html = files.pop("dist/index.html", None)
    if packaged_html is not None:
        public_text(files.get("README.md", b""), "README.md")
        if "evidence/source-README.md" in files:
            check("README.md" in files, "缺少应用使用说明")
            files["README.md"] = files.pop("evidence/source-README.md")
    legacy = set(files) == LEGACY_SOURCE_FILES and b"compose_views" not in files["scripts/build_static.py"]
    check(set(files) == SOURCE_FILES or legacy, "应用源码缺失或含无关文件")
    h = sha256()
    for name in sorted(files, key=PurePosixPath):
        h.update(name.encode())
        h.update(files[name])
        public_text(files[name], name)
        if platform is not None and name.startswith(("app-baseline/", "scripts/")):
            check(files[name] == platform[name.replace("app-baseline/", "templates/", 1)], f"应用附带的构建或验收文件与平台不符 {name}")
    template = "app-baseline/static/src/"
    snapshot = json.loads(files["data/snapshot.json"])

    def text(name):
        return files[name].decode().replace("\r\n", "\n").replace("\r", "\n")

    shell = text("src/index.html")
    app_css = text("src/styles.css")
    modern = b"OVERFLOW_GUARD" in files["scripts/build_static.py"]
    if modern:
        problem = shell_problem(shell, app_css)
        check(not problem, f"应用外壳不合规：{problem}")
        stock = shell == text(template + "index.html")
        shared_custom_views = b"CUSTOM_SHELL_SHARED_VIEWS" in files["scripts/build_static.py"]
        styles, script = (compose_views(lambda name: text(template + name))
                          if stock or shared_custom_views else ("", ""))
        css = styles + "\n" + app_css + "\n" + OVERFLOW_GUARD
    else:
        check(files["src/index.html"] == files[template + "index.html"], "应用外壳与模板不符")
        styles, script = ((text(template + "evidence-workspace.css"), text(template + "evidence-workspace.js"))
                          if legacy else compose_views(lambda name: text(template + name)))
        css = app_css + "\n" + styles
    result = render(shell, css, script, text("src/app.js"), snapshot,
                    inline_scripts_only=b"INLINE_SCRIPTS_ONLY" in files["scripts/build_static.py"]).encode()
    if packaged_html is not None:
        check(packaged_html == result, "源码包中的成品与重新构建的页面不同")
    return snapshot, result, "sha256:" + h.hexdigest()


def verify_trace(replay):
    run, events = replay["run"], replay["events"]
    check([e["seq"] for e in events] == list(range(1, len(events) + 1)), "事件不连续")
    check(events and events[0]["type"] == "run_created" and events[-1]["type"] == "run_completed"
          and events[-1]["payload"]["source_revision"] == run["source_revision"], "缺少任务首尾事件")
    check(all(item["run_id"] == run["id"] for group in ("events", "artifacts", "conflicts") for item in replay[group]),
          "发现其他任务数据")
    check(all("public" in a["visibility"] for a in replay["artifacts"]), "交付包含私有产物")
    check(all(c["status"] in {"decided", "superseded"} for c in replay["conflicts"]), "仍有未处理的分歧")
    calls, requests, responses, syncs, tools = Counter(), {}, {}, set(), set()
    started, completed, created, models = {}, {}, {}, {}
    model_replies = set()
    repeated_repairs = set()
    role_profiles = run.get("role_model_profiles") or {}
    role_fallbacks = run.get("role_model_fallbacks") or {}

    def allowed_models(actor):
        primary = role_profiles.get(actor, run.get("model_profile"))
        return [primary, *role_fallbacks.get(actor, [])]

    usage = []
    actions = []
    counts = Counter(e["type"] for e in events)
    interventions = Counter()
    for e in events:
        kind, p = e["type"], e["payload"]
        if kind in HUMAN_EVENTS:
            actions.append({"seq": e["seq"], "type": kind, "actor": e["actor"]})
            if e["actor"] == "local-user":
                interventions[kind] += 1
        if kind in ("mcp_call", "mcp_result"):
            key = (e["actor"], p["task_id"], p["tool"], p.get("call_id"))
            if kind == "mcp_call":
                calls[key] += 1
            else:
                check(calls[key] > 0, "MCP 结果缺少匹配调用")
                calls[key] -= 1
                if p["ok"] is True:
                    tools.add(p["tool"])
        elif kind == "a2a_message":
            mid = p["message_id"]
            if p["direction"] == "request":
                check(mid not in requests, "A2A 请求重复")
                requests[mid] = (p["task_id"], e["actor"], p["attempt"])
            else:
                check(p["direction"] == "response" and mid in requests and mid not in responses
                      and requests[mid][:2] == (p["task_id"], e["actor"]), "A2A 请求与响应不匹配")
                responses[mid] = p
        elif kind == "a2a_status_sync":
            syncs.add(p["remote_id"])
        elif kind in ("task_started", "task_completed"):
            stages = started if kind == "task_started" else completed
            key = (p["task_id"], p["attempt"])
            check(key not in stages, "同一尝试有重复节点事件")
            stages[key] = e["seq"]
        elif kind == "artifact_created":
            key = (p["artifact_id"], p["version"])
            check(key not in created, "重复的产物创建事件")
            created[key] = e
        elif kind == "automatic_repair" and p.get("repeated"):
            repeated_repairs.add((p["repair_target"], p["target_attempt"]))
        elif kind == "model_fallback":
            chain = allowed_models(e["actor"])
            source, destination = p.get("from_model"), p.get("to_model")
            retry = (p.get("task_id"), p.get("attempt")) in repeated_repairs
            # During a repeated repair the pinned chain can wrap once. A healthy
            # primary remains available if all alternate endpoints fail.
            check(source in chain and destination in chain and source != destination
                  and (retry or destination != chain[0])
                  and chain[(chain.index(source)+1) % len(chain)] == destination
                  and p.get("reason"), "模型降级记录与原主备链不符")
        elif kind == "model_request":
            check(p["request_id"] not in models and p["scene_revision"] == run["scene_revision"]
                  and p.get("model_profile") in allowed_models(e["actor"]), "模型请求重复、模型或场景版本不符")
            models[p["request_id"]] = (p["task_id"], e["actor"], p["attempt"])
        elif kind == "model_response":
            check(models.get(p["request_id"]) == (p["task_id"], e["actor"], p["attempt"])
                  and p["request_id"] not in model_replies, "模型响应与请求不匹配")
            model_replies.add(p["request_id"])
            tokens = (p.get("usage") or {}).get("total_tokens")
            if type(tokens) is int:
                usage.append(tokens)
    check(not any(calls.values()) and len(tools) >= 5, "MCP 调用未闭合或成功工具不足五种")
    expected_syncs = {f"{run['id']}:{task}:{attempt}" for task, _, attempt in requests.values()}
    check(requests and requests.keys() == responses.keys() and syncs == expected_syncs, "A2A 派发、状态同步或响应缺失")
    tasks = {t["task_id"]: t for t in run["plan"]["tasks"]}
    states = {s["task_id"]: s for s in run["task_states"]}
    check(all("model_profile" not in state or state["model_profile"] in allowed_models(tasks[state["task_id"]]["agent_id"])
              for state in states.values()), "任务实际执行模型不在原主备链中")
    refs = {(a["artifact_id"], a["version"]): a for a in replay["artifacts"]}
    check(len(refs) == len(replay["artifacts"]) and len(tasks) == len(run["plan"]["tasks"]), "产物版本或任务编号重复")
    check(all(key in created and created[key]["actor"] == artifact["producer"] and
              created[key]["payload"].get("source_refs", []) == artifact.get("source_refs", [])
              for key, artifact in refs.items()), "公开产物缺少对应创建事件或引用不符")
    for key, task in tasks.items():
        state = states[key]
        mid, ref = state["message_id"], state["artifact_ref"]
        begin = started[key, state["attempt"]]
        end = completed[key, state["attempt"]]
        check(all(completed[dep, states[dep]["attempt"]] < begin for dep in task["depends_on"])
              and begin < created[key, ref["version"]]["seq"] < end, f"{key} 依赖顺序或产物版本不符")
        check(state["status"] == responses[mid]["state"] == "completed"
              and requests[mid] == (key, task["agent_id"], state["attempt"])
              and ref == responses[mid]["artifact_ref"] and ref["artifact_id"] == key
              and refs[key, ref["version"]]["producer"] == task["agent_id"], f"{key} 的任务、消息或产物不一致")
    metrics = run["metrics"]
    check(metrics["event_count"] == len(events) and metrics["mcp_calls"] == counts["mcp_call"]
          and metrics["a2a_messages"] == counts["a2a_message"]
          and metrics["human_interventions"] == sum(interventions.values()), "回放计数不符")
    if "model_calls" in metrics:
        check(metrics["model_calls"] == len(models) and metrics["usage_reports"] == len(usage)
              and metrics["reported_tokens"] == (sum(usage) if usage else None), "模型调用或用量计数不符")
        for kind, field in (("model_response", "model_duration_ms"), ("mcp_result", "tool_duration_ms")):
            check(metrics[field] == sum(e["payload"].get("duration_ms", 0) for e in events if e["type"] == kind),
                  "调用耗时计数不符")
    return {"events": len(events), "mcp_tools": sorted(tools), "a2a_requests": len(requests),
            "a2a_syncs": len(syncs), "a2a_tasks": {k: f"{run['id']}:{k}:{states[k]['attempt']}" for k in tasks},
            "local_user_events": dict(interventions), "decision_events": actions,
            "model_requests": len(models), "model_responses": len(model_replies),
            "reported_tokens": sum(usage) if usage else None, "usage_reports": len(usage)}


def verify_record_browser(snapshot, design, query, report):
    """Reconcile the browser observations with the frozen query and object set."""
    delivery = snapshot["scene"].get("delivery") or {}
    primary = design.get("verified_context", {}).get("primary_type")
    check(primary and query.get("type") == primary, "原始记录类型与专家查询不一致")
    typ = (delivery.get("workspace") or {}).get("object_type") or delivery.get("primary_type") or primary
    expected = sorted(o["id"] for o in snapshot["objects"] if o["type"] == typ)
    check(expected and snapshot.get("record_view") == {"object_type":typ, "count":len(expected)},
          "原始记录配置与冻结快照不一致")
    actual = report.get("record_browser") or {}
    check(actual.get("object_type") == typ and actual.get("ids") == expected and
          "record-membership" in report["domain_checks"] and "record-details" in report["domain_checks"],
          "原始记录清单与浏览器验收结果不一致")
    subset = actual.get("filtered_ids")
    check(isinstance(subset, list) and all(isinstance(k,str) for k in subset)
          and subset == sorted(set(subset)) and set(subset) < set(expected)
          and (len(expected)==1 or subset), "原始记录筛选范围有误")


def verify_application_code(snapshot, design, implementation, events, source):
    """Bind the final developer artifact to the archived module, not to the full HTML.

    The build also freezes data and the platform UI. Its revision can differ from
    the repository revision immediately after applying the developer's patch.
    """
    filename = "src/app.js"
    check(source.strip() and implementation.get("files") == [filename]
          and implementation.get("source_files") == {filename: source.decode("utf-8")},
          "开发产物与应用源码中的 src/app.js 不一致")
    selected = design.get("charts") or []
    charts = snapshot.get("analysis_charts") or []
    fields = ("axis", "measure", "style", "sort")
    check(selected == [{k: c.get(k) for k in fields} for c in charts],
          "架构选择与交付专题分析不符")
    # Inspect the last completed attempt only. A previous patch or a model
    # response for another task must not count as evidence for this source.
    task = [e for e in events if e["payload"].get("task_id") == "implementation"]
    start = max((i for i, e in enumerate(task) if e["type"] == "task_started"), default=-1)
    check(start >= 0, "缺少开发任务")
    attempt = task[start]["payload"]["attempt"]
    response = patch = applied = None
    for e in task[start + 1:]:
        data = e["payload"]
        if e["type"] == "task_completed" and data["attempt"] == attempt:
            break
        if (e["type"] == "model_response" and data.get("attempt") == attempt
                and data.get("output_schema") == "CodeChange" and data.get("http_status") == 200):
            response = e["seq"]
        if e["type"] == "mcp_call" and data["tool"] == "repo_apply_patch":
            patch = data["call_id"] if response and data["arguments"].get("files") == [filename] else None
            applied = None
        if (e["type"] == "mcp_result" and data["tool"] == "repo_apply_patch" and patch
                and data["call_id"] == patch and data.get("ok") is True):
            result = data["result"]
            if (result.get("files") == [filename] and result.get("source_revision")
                    and result["source_revision"] == implementation.get("source_revision")):
                applied = e["seq"]
    else:
        raise ValueError("开发任务未完成")
    check(response and applied and response < applied, "开发任务的模型响应、写入事件或版本不符")
    return {"file": filename, "sha256": digest(source), "model_event": response,
            "patch_event": applied, "chart_count": len(charts)}


def verify_case(files, platform=None, runtime=None):
    check(set(files) == CASE_FILES, "交付文件集合不匹配")
    for name, content in files.items():
        if name != "source.zip":
            public_text(content, name)
    manifest = json.loads(files["run-manifest.json"])
    check(manifest["files"] == {n: digest(files[n]) for n in CASE_FILES - {"run-manifest.json"}}, "交付文件摘要不符")
    replay = json.loads(files["replay.json"])
    run = replay["run"]
    check(ID.fullmatch(run["id"]) and ID.fullmatch(run["scene_id"]), "非法任务或场景编码")
    check(run["id"] == manifest["run_id"] == replay["manifest"]["run_id"]
          and replay["manifest"]["format"] == "agent-replay/v1" and run["status"] == manifest["status"] == "completed",
          "任务标识或状态不一致")
    snapshot, html, revision = rebuild(files["source.zip"], platform)
    scene = snapshot["scene"]
    check(scene["id"] == manifest["scene_id"] == run["scene_id"] and scene["kind"] == manifest["scene_kind"]
          and scene["revision"] == manifest["scene_revision"] == run["scene_revision"]
          and scene["data_snapshot"] == manifest["data_snapshot"], "场景版本、数据快照或业务类型不符")
    check(html == files["index.html"], "根据源码重建的应用与交付页面不同")
    check(revision == manifest["source_revision"] == run["source_revision"], "应用源码版本不符")
    check(run["demo_url"] == manifest["demo_url"], "演示入口不匹配")
    trace = verify_trace(replay)
    reports = json.loads(files["test-report.json"])
    check(reports == [a for a in replay["artifacts"] if a["artifact_id"] in {"TestReport", "BuildArtifact", "QualityReport"}],
          "验收文件与回放产物不一致")

    def latest(name):
        return max((a for a in replay["artifacts"] if a["artifact_id"] == name), key=lambda a: a["version"])["content"]

    build, report, agent = latest("BuildArtifact"), latest("TestReport"), latest("AgentManifest")
    check(build["ok"] and build["sha256"] == digest(html) and build["source_revision"] == revision
          and build["demo_url"] == run["demo_url"] and report["ok"] and report["scene"] == scene["id"]
          and report == latest("quality"), "应用、构建或验收报告不一致")
    check(agent["team"] == run["team_snapshot"] and agent["scene_revision"] == scene["revision"]
          and agent["data_snapshot"] == scene["data_snapshot"] and agent.get("model_profile") == run.get("model_profile")
          and agent.get("role_model_profiles") == run.get("role_model_profiles")
          and agent.get("role_model_fallbacks") == run.get("role_model_fallbacks")
          and agent.get("role_model_policy") == run.get("role_model_policy"),
          "运行配置、团队或模型不一致")
    if "record_validation" in agent or "record_view" in snapshot or "record_browser" in report:
        check(agent.get("record_validation") == "primary-set/v1", "原始记录核验版本未知")
        verify_record_browser(snapshot, latest("design"), latest("objects"), report)
        trace["developer_module"] = verify_application_code(
            snapshot, latest("design"), latest("implementation"), replay["events"],
            read_zip(files["source.zip"])["src/app.js"])
    if "data_sha256" in agent:
        fields = ("scene", "objects", "links", "models", "sources", "metrics")
        calculated = digest(json.dumps({k: snapshot.get(k) for k in fields}, sort_keys=True, allow_nan=False).encode())
        check(calculated == agent["data_sha256"], "基础数据摘要不符")
    observed = agent.get("runtime_sha256") or None
    if runtime:
        check(observed == runtime, "回放与当前平台源码指纹不一致或回放未记录指纹")
    if "runtime_sha256" in manifest:
        check(manifest["runtime_sha256"] == observed, "导出清单运行指纹不符")
    tasks = {t["task_id"] for t in run["plan"]["tasks"]}
    binding = verify_scene_binding(scene, agent, platform)
    check(not binding or "domain_plan" in tasks, "核验函数未参与提案")
    proposal = verify_records(replay, snapshot, reports, manifest) if "domain_plan" in tasks else None
    return {"scene_id": scene["id"], "run_id": run["id"], "scene_revision": scene["revision"],
            "data_snapshot": scene["data_snapshot"], "runtime_sha256": observed, "source_revision": revision,
            "html_sha256": digest(html), "model": agent["model"], "proposal": proposal, **trace}


def read_verified_cases(root, runtime=None):
    """Read one exported run or an entire scene/run tree."""
    single = (root / "run-manifest.json").is_file()
    folders = [root] if single else sorted(p.parent for p in root.glob("*/*/run-manifest.json"))
    check(folders, "没有找到已导出的案例")
    seen = set()
    for folder in folders:
        files = read_case(folder)
        case = verify_case(files, runtime=runtime)
        if not single:
            check((folder.parent.name, folder.name) == (case["scene_id"], case["run_id"]),
                  "目录名与案例的场景或运行编号不一致")
        check(case["run_id"] not in seen, "重复的运行编号")
        seen.add(case["run_id"])
        yield case, files


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("path", type=Path, help="One run directory or a root containing scene/run directories")
    parser.add_argument("--require-current", action="store_true",
                        help="Also require that each run used this checkout's runtime")
    parser.add_argument("--report", type=Path)
    args = parser.parse_args()
    runtime = runtime_sha256() if args.require_current else None
    result = {"cases": [case for case, _ in read_verified_cases(args.path, runtime)]}
    report = json.dumps(result, ensure_ascii=False, indent=2)
    if args.report:
        with args.report.open("x", encoding="utf-8") as stream:
            print(report, file=stream)
    print(report)


if __name__ == "__main__":
    main()
