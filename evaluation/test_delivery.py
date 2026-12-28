"""Offline tests for selection, reproducibility, redaction and independent result checks."""
from copy import deepcopy
import io
import json
from pathlib import Path
import sys
import zipfile

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from delivery_identity import runtime_sha256
from offline_replay import question_panel, trace_reader
from release_questions import check_capture, FORMAT as QUESTION_FORMAT
from review_page import drawing, review_page
from verify_binding import user_revision, verify_binding, verify_scene_binding
from verify_delivery import (CASE_FILES, SOURCE_FILES, digest, public_text, read_zip, rebuild, read_verified_cases,
                             verify_application_code, verify_case, verify_record_browser)


def encoded(data):
    return json.dumps(data, ensure_ascii=False).encode()


def question_fixture():
    case = {"scene_id":"demo", "scene_revision":"v2", "html_sha256":"a"*64}
    role = {"id":"audit", "name":"复核员", "focus":"核算", "questions":["还有余量吗？"]}
    snapshot = {"scene":{"delivery":{"experience":{"roles":[role]}}}}
    answer = {"scope":"交付快照", "model_name":"model", "model_version":1, "role":"复核员",
              "reply":"请参考清单 <script>alert(1)</script>",
              "evidence":[{"id":"E1", "title":"余额", "detail":"余量 0"}]}
    sample = {"role_id":"audit", "question":"还有余量吗？",
              "attempts":[{"at":"2026-11-01T01:02:03+00:00", "status":502},
                          {"at":"2026-11-01T01:02:07+00:00", "status":200, "answer":answer}]}
    return ({"format":QUESTION_FORMAT, "cases":{"run-1":{**case, "samples":[sample]}}},
            {"run-1":case}, {"run-1":snapshot})


def test_application_questions_keeps_all_attempts_and_escapes_model_text():
    report, cases, snapshots = question_fixture()
    assert check_capture(report, cases, snapshots)["run-1"] == {
        "questions":1, "first_pass":0, "answered":1, "retries":1, "with_tables":0}
    item = report["cases"]["run-1"]
    html = question_panel("run-1", snapshots["run-1"], item)
    assert "HTTP 502 → 返回解读" in html and "复核员" in html and "查看 1 条依据" in html
    assert "<script>" not in html and "&lt;script&gt;" in html
    assert question_panel("", {}, None) == ""
    answer = item["samples"][0]["attempts"][1]["answer"]
    answer.update(reply="", interpretation_unavailable=True,
                  table={"kind":"items", "source":"E1", "rows":[], "title":"核对", "summary":"0 条"})
    result = check_capture(report, cases, snapshots)["run-1"]
    assert result["answered"] == 0 and result["with_tables"] == 1
    assert "仅有清单" in question_panel("run-1", snapshots["run-1"], item)


@pytest.mark.parametrize("change", [
    lambda item, sample, attempts, answer: item.update(scene_revision="v1"),
    lambda item, sample, attempts, answer: item.update(html_sha256="0"*64),
    lambda item, sample, attempts, answer: sample.update(question="用户私人问题"),
    lambda item, sample, attempts, answer: sample.update(role_id="other"),
    lambda item, sample, attempts, answer: sample.update(attempts=[]),
    lambda item, sample, attempts, answer: attempts[0].update(at="2026-11-01T03:00:00+00:00"),
    lambda item, sample, attempts, answer: attempts[0].update(status=401),
    lambda item, sample, attempts, answer: attempts[0].update(status=200, answer=answer),
    lambda item, sample, attempts, answer: answer.update(role="其他"),
    lambda item, sample, attempts, answer: answer.update(scope="本地试算"),
    lambda item, sample, attempts, answer: answer.update(headers={}),
    lambda item, sample, attempts, answer: answer.update(reply=""),
    lambda item, sample, attempts, answer: answer.update(evidence=answer["evidence"]*2),
])
def test_application_questions_rejects_mixed_versions_private_input_and_invalid_attempts(change):
    report, cases, snapshots = question_fixture()
    item = report["cases"]["run-1"]
    sample = item["samples"][0]
    attempts = sample["attempts"]
    change(item, sample, attempts, attempts[-1]["answer"])
    with pytest.raises(ValueError):
        check_capture(report, cases, snapshots)


def test_record_report_reconciles_full_set_and_filter_with_the_expert_evidence():
    snapshot = {"scene":{}, "record_view":{"object_type":"firm", "count":2},
                "objects":[{"id":"x","type":"product"},{"id":"a","type":"firm"},{"id":"b","type":"firm"}]}
    design = {"verified_context":{"primary_type":"firm","object_count":1}}
    query = {"type":"firm"}
    report = {"domain_checks":["record-membership", "record-details"],
              "record_browser":{"object_type":"firm", "ids":["a","b"], "filtered_ids":["a"]}}
    verify_record_browser(snapshot, design, query, report)
    for change in [{"ids":["a"]},{"ids":["a","x"]},{"filtered_ids":[]},{"filtered_ids":["a","a"]},
                   {"filtered_ids":["a","b"]},{"filtered_ids":["x"]},{"object_type":"product"}]:
        modified = {**report, "record_browser":{**report["record_browser"], **change}}
        with pytest.raises(ValueError, match="原始记录"):
            verify_record_browser(snapshot, design, query, modified)
    with pytest.raises(ValueError, match="专家查询"):
        verify_record_browser(snapshot, design, {"type":"product"}, report)


def test_portal_counts_only_direct_downstream_paths_even_for_firms_with_other_products():
    links = [{"type": "subject", "source": "price", "target": "feed"},
             {"type": "downstream", "source": "feed", "target": "part"},
             {"type": "downstream", "source": "feed", "target": "unserved"},
             {"type": "downstream", "source": "part", "target": "two-hops"},
             {"type": "operates", "source": "firm", "target": "part"},
             {"type": "operates", "source": "firm", "target": "two-hops"},
             {"type": "operates", "source": "firm", "target": "unrelated"}]
    svg = drawing(None, {}, {"links": links}, {"firm"})
    assert svg.count("<rect ") == 2 and 'width="0.0"' in svg
    assert drawing(None, {}, {"links": links[:4]}, {"firm"}).count('width="0.0"') == 2


def zipped(files):
    stream = io.BytesIO()
    with zipfile.ZipFile(stream, "w") as archive:
        for name, data in files.items():
            archive.writestr(name, data)
    return stream.getvalue()


def case():
    # A tiny deterministic synthetic protocol fixture. No service, private DB or model.
    scene = {"id": "demo", "kind": "fixture", "data_snapshot": "v1", "revision": "rev1"}
    source = {n: (ROOT / n.replace("app-baseline/", "templates/", 1)).read_bytes() if n.startswith(("scripts/", "app-baseline/"))
              else b"" for n in SOURCE_FILES}
    source.update({"src/index.html": source["app-baseline/static/src/index.html"],
                   "src/styles.css": (ROOT / "templates/static/src/styles.css").read_bytes(),
                   "src/app.js": b"void 0;",
                   "data/snapshot.json": encoded({"scene": scene})})
    src = zipped(source)
    _, html, rev = rebuild(src)
    run_id = "run-abc"
    demo = f"/api/agent/runs/{run_id}/demo"
    config = {"model": "mock", "team": {}, "scene_revision": "rev1", "data_snapshot": "v1",
              "runtime_sha256": runtime_sha256()}
    report = {"ok": True, "scene": "demo"}
    build = {"ok": True, "sha256": digest(html), "source_revision": rev, "demo_url": demo}
    artifacts = [{"run_id": run_id, "artifact_id": name, "producer": "tester", "visibility": ["public"],
                  "version": 1, "content": content}
                 for name, content in (("AgentManifest", config), ("TestReport", report), ("BuildArtifact", build),
                                       ("quality", report))]
    events = []

    def event(kind, **kw):
        events.append({"seq": len(events) + 1, "type": kind, "actor": "tester", "payload": kw, "run_id": run_id})

    ref = {"artifact_id": "quality", "version": 1}
    event("run_created")
    event("artifact_created", artifact_id="AgentManifest", version=1)
    event("a2a_message", direction="request", task_id="quality", attempt=1, message_id="m")
    event("a2a_status_sync", remote_id=f"{run_id}:quality:1")
    event("task_started", task_id="quality", attempt=1)
    for i in range(5):
        event("mcp_call", tool=f"tool{i}", task_id="quality")
        event("mcp_result", tool=f"tool{i}", task_id="quality", ok=True)
    for name in ("TestReport", "BuildArtifact", "quality"):
        event("artifact_created", artifact_id=name, version=1)
    event("task_completed", task_id="quality", attempt=1, artifact_ref=ref)
    event("a2a_message", direction="response", state="completed", task_id="quality", artifact_ref=ref, message_id="m")
    event("run_completed", source_revision=rev)
    manifest = {"scene_id": "demo", "scene_revision": "rev1", "status": "completed", "demo_url": demo,
                "source_revision": rev}
    run = {**manifest, "id": run_id, "team_snapshot": {}, "plan": {"tasks": [
           {"task_id": "quality", "agent_id": "tester", "depends_on": []}]},
           "task_states": [{"message_id": "m", "artifact_ref": ref, "task_id": "quality", "status": "completed", "attempt": 1}],
           "metrics": {"event_count": len(events), "mcp_calls": 5, "a2a_messages": 2, "human_interventions": 0}}
    replay = {"manifest": {"format": "agent-replay/v1", "run_id": run_id}, "events": events, "run": run,
              "conflicts": [], "artifacts": artifacts}
    files = {"source.zip": src, "index.html": html, "replay.json": encoded(replay),
             "test-report.json": encoded(artifacts[1:3])}
    manifest.update(run_id=run_id, scene_kind="fixture", data_snapshot="v1", files={k: digest(v) for k, v in files.items()})
    files["run-manifest.json"] = encoded(manifest)
    return files


@pytest.mark.parametrize("legacy_readme", [False, True])
def test_source_bundle_keeps_the_verified_page_and_revision(legacy_readme):
    files = case()
    source = read_zip(files["source.zip"])
    expected = rebuild(files["source.zip"])
    source["dist/index.html"] = files["index.html"]
    if legacy_readme:
        source["evidence/source-README.md"] = source["README.md"]
        source["README.md"] = b"# Application and source\n"
    assert rebuild(zipped(source)) == expected
    source["dist/index.html"] += b"\n"
    with pytest.raises(ValueError, match="成品与重新构建的页面不同"):
        rebuild(zipped(source))


def test_offline_replay_escapes_source_and_uses_selected_run_without_javascript():
    files = case()
    checked = verify_case(files)
    replay = json.loads(files["replay.json"])
    script = "</code></pre><script>alert('x')</script>"
    replay["run"]["requirement"] = script
    replay["artifacts"].append({"artifact_id":"implementation", "visibility":["public"], "version":1,
                                "content":{"source_files":{"src/app.js":script}}})
    checked["developer_module"] = {"file":"src/app.js", "sha256":digest(script.encode()),
                                   "model_event":35, "patch_event":37}
    snapshot = {"case_comparison":{"decision":{"rationale":script}},
                "analysis_charts":[{"title":script}]}
    body = trace_reader(checked, script, "evidence/demo/run-abc/", replay, snapshot, "协商", "teal")
    assert "<script" not in body and body.count("&lt;script&gt;") == 5
    assert 'id="replay-run-abc"' in body and "evidence/demo/run-abc/replay.json" in body
    assert "5 次工具" in body and "模型响应事件 #35" in body and "工具写入结果 #37" in body
    assert body.count('<details class="step">') == 1 and f'全部事件 · {len(replay["events"])}' in body
    # Even when a public module exists, omit its preview without a verified binding.
    checked.pop("developer_module")
    assert "查看开发产物" not in trace_reader(checked, "demo", "", replay, {}, "", "teal")


def test_developer_module_requires_final_response_patch_and_matching_architecture():
    files = {"src/app.js":"void 0;\n"}
    implementation = {"files":list(files), "source_files":files, "source_revision":"before-build"}
    chart = {"axis":"G2", "style":"bars", "measure":"M1", "sort":"asc"}
    design = {"charts":[chart]}
    snapshot = {"analysis_charts":[{**chart, "title":"核对"}]}
    events = []

    def event(kind, **payload):
        events.append({"seq":len(events)+1, "type":kind, "payload":{"task_id":"implementation", **payload}})

    event("task_started", attempt=2)
    event("model_response", attempt=2, output_schema="CodeChange", http_status=200)
    event("mcp_call", tool="repo_apply_patch", call_id="p", arguments={"files":list(files)})
    event("mcp_result", tool="repo_apply_patch", call_id="p", ok=True,
          result={"files":list(files), "source_revision":"before-build"})
    event("task_completed", attempt=2)
    args = (snapshot, design, implementation, events)
    original = files["src/app.js"].encode()
    assert verify_application_code(*args, original) == {
        "file":"src/app.js", "sha256":digest(original), "model_event":2, "patch_event":4, "chart_count":1}
    with pytest.raises(ValueError, match="开发产物"):
        verify_application_code(*args, original + b" ")
    with pytest.raises(ValueError, match="架构选择"):
        verify_application_code({}, design, implementation, events, original)
    for i, change in [(1, {"attempt":1}), (1, {"http_status":500}), (1, {"task_id":"design"}),
                      (3, {"call_id":"q"}), (3, {"ok":False}), (3, {"result":{"source_revision":"other"}})]:
        altered = deepcopy(events)
        altered[i]["payload"].update(change)
        with pytest.raises(ValueError, match="开发任务"):
            verify_application_code(snapshot, design, implementation, altered, original)
    event("task_started", attempt=3)
    event("task_completed", attempt=3)
    with pytest.raises(ValueError, match="开发任务"):
        verify_application_code(*args, original)


def test_builtin_function_bindings():
    for p in (ROOT / "data/scene-packages").glob("*.json"):
        binding = json.loads(p.read_bytes())["scene"]["delivery"].get("validation") or {}
        verify_binding(binding.get("function"))


def published_check():
    source = ("def check_budget(snapshot: dict, arguments: dict) -> dict:\n"
              "    if arguments['operation'] == 'prepare':\n"
              "        return {'result': {'facts': {}, 'instructions': '预算 < 10 & 费用 > 0'}}\n"
              "    return {'result': {}}\n")
    scene = json.loads((ROOT / "tests/fixtures/catalog.json").read_text())["transfer"]["scene"]
    definition = {
        "code": "check_budget", "version": 1, "status": "published", "origin": "user",
        "content": source, "source_sha256": digest(source.encode()), "name": "经费核对",
        "description": "演练\u2028调拨\u2029", "scene_id": scene["id"], "capability": scene["kind"],
        "base_function": scene["delivery"]["validation"]["function"],
        "input_fields": [{"type": "integer", "required": True, "code": "budget", "label": "预算"}],
        "dependencies": {"objects": {"branch": ["cost"]}},
        "params": [{"name": name, "code": code, "type": "dict", "inputType": mode, "uiType": "", "idx": i}
                   for i, (code, name, mode) in enumerate((("snapshot", "已发布快照", "input"),
                   ("arguments", "调用参数", "input"), ("result", "核验结果", "output")), 1)],
    }
    definition["revision"] = user_revision(definition)
    scene["delivery"]["validation"] = {"function": {k: definition[k] for k in ("code", "revision")}}
    return scene, {"function_definition": definition, "validation": scene["delivery"]["validation"]}


def test_published_function_needs_only_its_own_definition_and_compiled_base():
    scene, agent = published_check()
    directory = ROOT / "ontology/functions"
    bundle = {p.relative_to(ROOT).as_posix(): p.read_bytes() for p in directory.iterdir() if p.is_file()}
    assert verify_scene_binding(scene, agent, bundle) == scene["delivery"]["validation"]["function"]
    assert verify_scene_binding(scene, agent) == scene["delivery"]["validation"]["function"]
    with pytest.raises(ValueError, match="缺少对应函数版本"):
        verify_scene_binding(scene, {})
    with pytest.raises(ValueError, match="场景绑定"):
        verify_scene_binding(dict(scene, id="unrelated"), agent)
    with pytest.raises(ValueError, match="缺少对应函数版本"):
        bundle["ontology/functions/transfer.py"] += b"changed"
        verify_scene_binding(scene, agent, bundle)
    d = agent["function_definition"]
    for modified, error in [
        (dict(d, content="other"), "源码摘要"),
        (dict(d, status="draft"), "未发布"),
        (dict(d, trials={}), "额外数据"),
        (dict(d, origin="registry"), "未发布"),
        (dict(d, input_fields=[]), "定义版本摘要"),
        (dict(d, dependencies={}), "定义版本摘要"),
        (dict(d, content="other", source_sha256=digest(b"other")), "定义版本摘要"),
    ]:
        with pytest.raises(ValueError, match=error):
            verify_scene_binding(scene, dict(agent, function_definition=modified))
    # Even a consistent replacement of the definition hash cannot drop a mandatory base.
    reduced = {k: v for k, v in d.items() if k != "base_function"}
    reduced["revision"] = user_revision(reduced)
    ref = {"code": d["code"], "revision": reduced["revision"]}
    with pytest.raises(ValueError, match="内置必检"):
        verify_binding(ref, definition=reduced, scene_id=d["scene_id"])
    reduced.update(capability="other", scene_id="other")
    reduced["revision"] = user_revision(reduced)
    verify_binding(dict(ref, revision=reduced["revision"]), definition=reduced, scene_id="other", capability="other")


def test_verify_case_directory_and_offline_index(tmp_path):
    folder = tmp_path / "demo" / "run-abc"
    folder.mkdir(parents=True)
    for name, data in case().items():
        (folder / name).write_bytes(data)
    (folder / "extra.json").write_bytes(b"private")
    [(info, files)] = read_verified_cases(tmp_path, runtime_sha256())
    assert set(files) == CASE_FILES
    assert info["run_id"] == "run-abc"
    assert list(read_verified_cases(folder)) == [(info, files)]
    page = review_page(tmp_path)
    assert 'href="demo/run-abc/index.html"' in page
    assert 'href="demo/run-abc/replay.json"' in page
    assert "extra.json" not in page
    with pytest.raises(ValueError, match="指纹"):
        list(read_verified_cases(folder, "wrong"))
    (tmp_path / "demo").rename(tmp_path / "other")
    with pytest.raises(ValueError, match="目录名"):
        list(read_verified_cases(tmp_path))


@pytest.mark.parametrize("target", ["index.html", "replay.json", "source.zip"])
def test_case_rejects_forgery_even_after_manifest_rehash(target):
    files = case()
    if target == "index.html":
        files[target] += b" modified"
    elif target == "replay.json":
        replay = json.loads(files[target])
        replay["events"][3]["run_id"] = "unrelated"
        files[target] = encoded(replay)
    else:
        source = read_zip(files[target])
        source[".env"] = b"not allowed"
        files[target] = zipped(source)
    manifest = json.loads(files["run-manifest.json"])
    manifest["files"][target] = digest(files[target])
    files["run-manifest.json"] = encoded(manifest)
    with pytest.raises(ValueError, match="重建|其他任务|无关文件"):
        verify_case(files)


@pytest.mark.parametrize("path", ("../nested", "/absolute", "x/../b", "x\\b", "c:/x"))
def test_unsafe_archive(path):
    with pytest.raises(ValueError, match="ZIP"):
        read_zip(zipped({path: b"bad"}))


def test_rebuild_matches_build_static_for_stock_and_custom_shell(tmp_path):
    from build_static import build

    baseline = ROOT / "templates/static/src"
    custom_shell = """<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>自定义外壳</title>
<link rel="stylesheet" href="https://cdn.jsdelivr.net/npm/antd@5/reset.css">
<!-- APP_STYLES --></head><body>
<header class="page-header"><h1 id="app-title"></h1><p id="app-description"></p></header>
<section id="filter-bar"></section><section id="summary"></section>
<main class="workspace"><div id="result-list"></div><aside id="result-detail"></aside></main>
<!-- APP_SNAPSHOT --><!-- APP_SCRIPT --></body></html>\n"""
    custom_css = "body{margin:0;color:#111}" + ".page-header{padding:16px}" * 20 + "\n"
    for label, shell_bytes, css_bytes in [
        ("stock", (baseline / "index.html").read_bytes(), (baseline / "styles.css").read_bytes()),
        ("custom", custom_shell.encode("utf-8"), custom_css.encode("utf-8")),
    ]:
        ws = tmp_path / label
        (ws / "src").mkdir(parents=True)
        (ws / "data").mkdir()
        (ws / "tests").mkdir()
        (ws / "src/index.html").write_bytes(shell_bytes)
        (ws / "src/styles.css").write_bytes(css_bytes)
        (ws / "src/app.js").write_text("void 0;\n", encoding="utf-8")
        (ws / "data/snapshot.json").write_bytes(encoded({"scene": {"id": "demo", "kind": "fixture", "revision": "r1"}}))
        (ws / "tests/acceptance.json").write_text("[]\n", encoding="utf-8")
        (ws / "README.md").write_text("# demo\n", encoding="utf-8")
        report = build(ws)
        built = (ws / "dist/index.html").read_bytes()
        script_policy = built.split(b"script-src ", 1)[1].split(b";", 1)[0]
        assert b"sha256-" in script_policy and b"https:" not in script_policy
        assert b"style-src 'unsafe-inline' https://cdn.jsdelivr.net" in built
        # A custom visual shell must not silently remove the shared business views.
        assert b"function operations(env)" in built
        assert b"Domain workspaces use the same published objects" in built
        archive = {
            n: (ROOT / n.replace("app-baseline/", "templates/", 1)).read_bytes() if n.startswith(("scripts/", "app-baseline/"))
            else (ws / n).read_bytes()
            for n in SOURCE_FILES
        }
        _, rebuilt, _ = rebuild(zipped(archive))
        assert rebuilt == built
        assert digest(rebuilt) == report["sha256"]


@pytest.mark.parametrize("data", [b'{"api_key":"synthetic"}', b'{"sealed_key":"synthetic"}',
                                  b"Bearer synthetic-example", b"https://user:synthetic@example.invalid",
                                  encoded({"text": json.dumps({"Authorization": "synthetic"})})])
def test_sensitive_fields_never_echo_value(data):
    with pytest.raises(ValueError) as error:
        public_text(data, "demo")
    assert "synthetic" not in str(error.value)


def test_export_refuses_leak_before_first_write(tmp_path):
    import httpx
    from public_delivery import export

    files = case()
    replay = json.loads(files["replay.json"])
    run = {**replay["run"], "updated_at": "2026-12-12T14:00:00Z"}
    replay["run"]["requirement"] = "Bearer synthetic-example"

    def respond(request):
        assert request.method == "GET"
        if request.url.path.endswith("/source/download"):
            return httpx.Response(200, content=files["source.zip"])
        if request.url.path.endswith("/replay"):
            return httpx.Response(200, json=replay)
        assert request.url.path == run["demo_url"]
        return httpx.Response(200, content=files["index.html"])

    out = tmp_path / "selection"
    with httpx.Client(base_url="https://example.invalid", transport=httpx.MockTransport(respond)) as client:
        with pytest.raises(ValueError, match="凭据"):
            export(client, run, "demo", out)
        assert not out.exists()
        replay["run"]["requirement"] = "example"
        manifest = export(client, run, "demo", out)
        assert manifest == export(client, run, "demo", out)
        assert manifest["runtime_sha256"] == runtime_sha256()
        with pytest.raises(ValueError, match="identifier"):
            export(client, run, "../outside", out)


def test_comparison_only_review_and_approved_delivery():
    from verify_discussion import verify_records

    ref = {"code": "sample", "revision": "fixed"}
    validation = {"function": ref}
    scene = {"id": "scene", "revision": "v1", "delivery": {"validation": validation}}
    states, events, artifacts = [], [], []
    run = {"status": "completed", "id": "run-test", "scene_id": "scene", "scene_revision": "v1",
           "task_states": states, "plan": {"tasks": []}, "validation": validation, "function_inputs": {}}
    replay = {"manifest": {"run_id": "run-test"}, "run": run, "artifacts": artifacts, "events": events, "conflicts": []}
    manifest = {"run_id": "run-test", "files": {"index.html": "html"}}
    contract = {"mapping": True, "compare": True, "snapshot_key": "custom_decision"}

    def emit(kind, actor, **payload):
        events.append({"seq": len(events) + 1, "actor": actor, "type": kind, "payload": payload})

    def record(task, content, refs=()):
        emit("artifact_created", task, artifact_id=task, version=1)
        states.append({"task_id": task, "status": "completed", "attempt": 1,
                       "artifact_ref": {"artifact_id": task, "version": 1}})
        artifacts.append({"artifact_id": task, "producer": task, "content": content, "version": 1, "source_refs": refs})

    def mcp(task, output, **args):
        params = {"tool": "ontology_run_function", "call_id": str(len(events)), "task_id": task}
        emit("mcp_call", "platform", **params, arguments={"scene_id": "scene", "revision": "v1", "arguments": args})
        emit("mcp_result", "platform", **params, ok=True, result={"function": ref, "result": output})

    def response(task, data, content):
        params = {"task_id": task, "attempt": 1, "request_id": task}
        emit("model_request", task, **params, scene_revision="v1",
             body={"messages": [{"role": "user", "content": json.dumps(data)}]})
        output_hash = digest(json.dumps(content, sort_keys=True, separators=(",", ":")).encode())
        emit("model_response", task, **params, http_status=200, result_sha256=output_hash)

    emit("function_prepared", "platform", function=ref, scene_revision="v1", inputs={}, contract=contract)
    agent = {"validation": validation, "function_inputs": {}}
    artifacts.append({"artifact_id": "AgentManifest", "version": 1, "content": agent})
    derived = {"剩余预算": 0}
    offers = {}
    for task, target in (("domain_plan", "north"), ("metric_plan", "south")):
        content = {"title": "title", "objective": "goal", "risk": "risk", "rationale": "reason", "assignments": {"a": target}}
        response(task, {}, content)
        mcp(task, derived, operation="validate", proposal=content)
        offers[task] = {**content, **derived, "id": task}
        record(task, offers[task])
    plans = {k: v["assignments"] for k, v in offers.items()}
    comparison = {"rows": [{"id": "a"}]}
    mcp("mediation", comparison, operation="compare", plans=plans)
    assessment = {"conflict": False, "preferred": "domain_plan", "reason": "either"}
    response("mediation", {"proposals": offers, "comparison": comparison}, assessment)
    record("mediation", {**assessment, "changes": comparison["rows"]}, ["domain_plan:v1", "metric_plan:v1"])
    record("design", {"decision": {"operator": "consensus", "option_id": "domain_plan"}})
    chosen = offers["domain_plan"]
    snapshot = {"scene": scene, "custom_decision": chosen,
                "verified_delivery": {"function": ref, "scene_revision": "v1", "inputs": {}, "candidate": chosen}}
    verified = {"function": ref, "scene_revision": "v1", "option_id": "domain_plan", "sha256": "html"}
    mcp("quality", dict(derived), operation="validate",
        proposal={k: v for k, v in chosen.items() if k != "id" and k not in derived})
    emit("delivery_verified", "platform", task_id="quality", **verified)
    report = {"ok": True, "observed": {"assignments": chosen["assignments"]}, "verification": verified}
    record("quality", report)
    reports = [{"artifact_id": "TestReport", "version": 1, "content": report}]
    result = verify_records(replay, snapshot, reports, manifest)
    assert result["verified_model_outputs"] == ["domain_plan", "metric_plan", "mediation"]
    agent["function_inputs"] = {"budget": 4}
    with pytest.raises(ValueError, match="运行清单"):
        verify_records(replay, snapshot, reports, manifest)
    agent["function_inputs"] = {}
    del run["validation"]
    with pytest.raises(ValueError, match="运行清单"):
        verify_records(replay, snapshot, reports, manifest)
    run["validation"] = validation
    for task in ("domain_plan", "mediation"):
        call = next(e["payload"]["arguments"]["arguments"] for e in events
                    if e["type"] == "mcp_call" and e["payload"]["task_id"] == task)
        call["budget"] = 4
        with pytest.raises(ValueError, match="条件改变"):
            verify_records(replay, snapshot, reports, manifest)
        del call["budget"]
    final = next(e["payload"]["result"] for e in events
                 if e["type"] == "mcp_result" and e["payload"]["task_id"] == "quality")
    final["result"] = {}
    with pytest.raises(ValueError, match="交付复算结果"):
        verify_records(replay, snapshot, reports, manifest)
    final["result"] = dict(derived)
    contract["validate_review"] = True
    with pytest.raises(ValueError, match="缺少最终核验"):
        verify_records(replay, snapshot, reports, manifest)
    contract["validate_review"] = False
    report["observed"]["assignments"] = plans["metric_plan"]
    with pytest.raises(ValueError, match="浏览器展示"):
        verify_records(replay, snapshot, reports, manifest)
