"""Audit exported expert discussions without a running service or any model key."""
import argparse
from collections import Counter
from hashlib import sha256
import json
from pathlib import Path
from zipfile import ZipFile

from verify_binding import verify_scene_binding

PROPOSAL_FIELDS = ("title", "objective", "rationale", "risk", "assignments")


def derived_fields(offer):
    """Every value outside the submitted proposal and its attribution comes from validation."""
    return {k: v for k, v in offer.items() if k not in PROPOSAL_FIELDS and k not in {"id", "producer", "proposer", "assignment_ref"}}


def check(condition, message):
    if not condition:
        raise ValueError(message)


def verify(folder):
    manifest = json.loads((folder / "run-manifest.json").read_bytes())
    for name in ("replay.json", "source.zip", "index.html", "test-report.json"):
        check(sha256((folder / name).read_bytes()).hexdigest() == manifest["files"][name], f"{name} 摘要不符")
    replay = json.loads((folder / "replay.json").read_bytes())
    with ZipFile(folder / "source.zip") as archive:
        snapshot = json.loads(archive.read("data/snapshot.json"))
    run = replay["run"]
    agent = max((a for a in replay["artifacts"] if a["artifact_id"] == "AgentManifest"),
                key=lambda a: a["version"])["content"]
    binding = verify_scene_binding(snapshot["scene"], agent)
    if (not binding and not run.get("validation") and not run.get("discuss")
            and not any(t["task_id"] == "domain_plan" for t in run["plan"]["tasks"])):
        return {"run_id": run["id"], "scene": run["scene_id"], "status": "not_applicable"}
    return verify_records(replay, snapshot, json.loads((folder / "test-report.json").read_bytes()), manifest)


def verify_records(replay, snapshot, reports, manifest):
    run = replay["run"]
    check(run["status"] == "completed" and run["id"] == manifest["run_id"] == replay["manifest"]["run_id"], "任务编号或状态不一致")
    check(snapshot["scene"]["revision"] == run["scene_revision"] and snapshot["scene"]["id"] == run["scene_id"], "场景快照不匹配")
    events = replay["events"]
    check([e["seq"] for e in events] == list(range(1, len(events) + 1)), "事件序号不连续")
    artifacts = {(a["artifact_id"], a["version"]): a for a in replay["artifacts"]}
    states = {s["task_id"]: s for s in run["task_states"] if s["status"] == "completed"}
    proposals = tuple(k for k in ("domain_plan", "metric_plan") if k in states)
    check(proposals and proposals[0] == "domain_plan", "没有可验证的方案")
    single = len(proposals) == 1
    members = set()
    verified_outputs = []
    delivery = snapshot["scene"].get("delivery") or {}
    discussion = delivery.get("discussion") or {}
    binding = (delivery.get("validation") or {}).get("function") or discussion.get("function")
    contract = {}
    check(not single or (binding and "mediation" not in states), "单方案缺少函数或多出评审")
    if binding:
        check(not any(discussion.get(k) for k in ("domain_focus", "metric_focus", "closed_site_id")), "场景预设专家观点或停用对象")
        prepared = [e["payload"] for e in events if e["type"] == "function_prepared"]
        check(len(prepared) == 1 and prepared[0]["function"] == binding
              and prepared[0]["scene_revision"] == run["scene_revision"], "核算函数或场景版本不符")
        contract = prepared[0].get("contract") or {}
        agent = max((a for a in replay["artifacts"] if a["artifact_id"] == "AgentManifest"),
                    key=lambda a: a["version"], default={}).get("content", {})
        if agent.get("validation") or agent.get("function_definition"):
            check(agent.get("validation") == run.get("validation") == {"function": binding}
                  and agent.get("function_inputs") == prepared[0]["inputs"], "运行清单与核算条件不符")
        if "validation" in run:
            check(run["validation"] == {"function": binding} and run["function_inputs"] == prepared[0]["inputs"],
                  "运行绑定或任务条件不一致")

    def verify_call(task, last, content, artifact):
        def relevant(e):
            p = e["payload"]
            return e["seq"] > last["seq"] and p.get("task_id") == task and p.get("tool") == "ontology_run_function"
        created = next(e for e in events if e["type"] == "artifact_created"
                       and e["payload"]["artifact_id"] == task and e["payload"]["version"] == artifact["version"])
        calls = [e for e in events if relevant(e) and e["seq"] < created["seq"] and e["type"] in ("mcp_call", "mcp_result")]
        if task not in proposals and not calls:
            # Mapping contracts can request a deterministic comparison before
            # review instead of running validation on a prose recommendation.
            mapping_only = contract.get("mapping") and not contract.get("validate_review")
            legacy_transfer = "contract" not in prepared[0] and "transfer_decision" in snapshot
            check(mapping_only or legacy_transfer, f"{task} 缺少最终核验")
            return
        check([e["type"] for e in calls] == ["mcp_call", "mcp_result"], f"{task} 缺少最终核验")
        request = calls[0]["payload"]["arguments"]
        check(request["scene_id"] == run["scene_id"] and request["revision"] == run["scene_revision"], "核验场景不一致")
        args = request["arguments"]
        check(args["operation"] == "validate" and args["proposal"] == content, f"{task} 核验内容与模型产物不一致")
        if task not in proposals and contract.get("validate_review"):
            check(args.get("plans") == {k: latest(k)["content"]["assignments"] for k in proposals}, "评审复算引用过期方案")
        check({k: v for k, v in args.items() if k not in {"operation", "proposal", "plans"}}
              == prepared[0]["inputs"], "核验时演练条件改变")
        response = calls[1]["payload"]
        check(calls[0]["payload"].get("call_id") == response.get("call_id"), "核验调用编号不一致")
        output = response["result"]
        check(response["ok"] and output["function"] == binding and not output.get("violation"), f"{task} 核验未通过")
        check(all(artifact["content"].get(k) == v for k,v in output["result"].items()), f"{task} 复算结果未采用")
        if task in proposals:
            check(output["result"] == derived_fields(artifact["content"]), f"{task} 复算结果缺失或多余")

    def latest(task):
        ref = states[task]["artifact_ref"]
        check(ref["artifact_id"] == task, f"{task} 产物归属错误")
        return artifacts[task, ref["version"]]

    def model_result(task):
        artifact = latest(task)
        actor = artifact["producer"]
        check(actor not in members, "提案、评估或投票角色重复")
        members.add(actor)
        trace = [e for e in events if e["actor"] == actor and e["payload"].get("task_id") == task
                 and e["payload"].get("attempt") == states[task]["attempt"]]
        requests = [e for e in trace if e["type"] == "model_request"]
        check(requests, f"{task} 缺少已发送请求")
        last = requests[-1]
        payload = last["payload"]
        check(payload["scene_revision"] == run["scene_revision"], f"{task} 使用了不同版本")
        response = next((e["payload"] for e in trace if e["type"] == "model_response" and e["seq"] > last["seq"]
                         and e["payload"]["request_id"] == payload["request_id"]
                         and e["payload"]["http_status"] == 200), None)
        check(response, f"{task} 未找到成功响应")
        if binding:
            check(response.get("result_sha256"), f"{task} 缺少模型结果摘要")
        if payload.get("output_schema") or response.get("result_sha256"):
            content = artifact["content"]
            if task in proposals:
                content = {k: content[k] for k in PROPOSAL_FIELDS if k in content}
            elif task == "mediation":
                content = {k: content[k] for k in ("preferred", "reason", "conflict")}
            raw = content
            if task in proposals and (ref := artifact["content"].get("assignment_ref")):
                request_data = json.loads(next(m["content"] for m in payload["body"]["messages"] if m["role"] == "user"))
                choices = request_data.get("mapping_choices") or {}
                check(ref in choices and choices[ref]["assignments"] == content.get("assignments"),
                      f"{task} 方案引用未按提案时的完整映射展开")
                raw = {k:v for k,v in content.items() if k != "assignments"}
                raw["assignment_ref"] = ref
            canonical = json.dumps(raw, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
            check(sha256(canonical.encode()).hexdigest() == response.get("result_sha256"), f"{task} 模型结果与产物不一致")
            verified_outputs.append(task)
            if binding:
                if task in proposals:
                    check(content.get("objective"), f"{task} 缺少自主目标")
                verify_call(task, last, content, artifact)
        for request in requests:
            messages = request["payload"]["body"]["messages"]
            data = json.loads(next(m["content"] for m in messages if m["role"] == "user"))
            if task in proposals:
                check("proposals" not in data, f"{task} 请求含对方提案")
                if binding:
                    check("focus" not in data, f"{task} 请求含指定立场")
            else:
                check(set(data["proposals"]) == set(proposals), "评审缺少提案")
                check("mediation" not in data and "votes" not in data, "表决请求包含评审倾向")
                check(not contract.get("compare") or "comparison" in data, "评审缺少本体比较结果")
                if "comparison" in data:
                    before = [e for e in events if e["seq"] < request["seq"]
                              and e["payload"].get("task_id") == task
                              and e["payload"].get("tool") == "ontology_run_function"
                              and e["type"] in ("mcp_call", "mcp_result")]
                    comparisons = [(a["payload"]["arguments"], b["payload"]["result"])
                                   for a,b in zip(before, before[1:])
                                   if a["type"] == "mcp_call" and b["type"] == "mcp_result" and b["payload"].get("ok")
                                   and a["payload"]["arguments"]["arguments"]["operation"] == "compare"]
                    check(comparisons, "缺少评审前的本体比较")
                    call, result = comparisons[-1]
                    check(call["scene_id"] == run["scene_id"] and call["revision"] == run["scene_revision"]
                          and result["function"] == binding and not result.get("violation")
                          and result["result"] == data["comparison"], "评审比较事实与本体返回不一致")
                    check({k: v for k, v in call["arguments"].items() if k not in {"operation", "plans"}}
                          == prepared[0]["inputs"], "比较时演练条件改变")
                    check(call["arguments"]["plans"] == {k: latest(k)["content"]["assignments"] for k in proposals},
                          "本体比较使用了过期名单")
                    if "changes" in artifact["content"]:
                        check(artifact["content"]["changes"] == data["comparison"].get("rows"), "差异行与本体比较不符")
                for key in proposals:
                    proposal = latest(key)
                    check(f"{key}:v{proposal['version']}" in artifact["source_refs"], "评审引用过期提案")
                    check(all(proposal["content"][k] == v for k, v in data["proposals"][key].items()), "评审输入与产物不符")
        return artifact["content"]

    offers = {key: model_result(key) for key in proposals}
    assessment = {} if single else model_result("mediation")
    conflicts = [c for c in replay["conflicts"] if c["status"] != "superseded"]
    check(len(conflicts) == int(bool(assessment.get("conflict") or assessment.get("requires_confirmation"))), "冲突与评审结果不符")
    decision = latest("design")["content"]["decision"]
    vote_tasks = [t["task_id"] for t in run["plan"]["tasks"] if t["output_schema"] == "OfferVote"]
    votes = Counter()
    if conflicts:
        choice = conflicts[0]["decision"]
        check(choice and conflicts[0]["status"] == "decided", "尚未裁决")
        check(all(decision.get(k) == choice.get(k) for k in ("operator", "option_id", "rationale", "based_on")), "设计未采用裁决")
        rows = [e for e in events if e["type"] == "conflict_decided" and e["payload"]["conflict_id"] == conflicts[0]["id"]]
        check(len(rows) == 1 and rows[0]["actor"] == choice["operator"]
              and all(rows[0]["payload"].get(k) == v for k, v in choice.items()), "裁决事件与操作人不一致")
        options = {o["id"]: o for o in conflicts[0]["options"]}
        check(all(options.get(k) == v for k, v in offers.items()), "裁决引用过期方案")
        if choice["option_id"] == "manual_plan":
            check(run["decision_mode"] == "human" and choice["based_on"] in offers, "改案缺少原始方案")
            offers["manual_plan"] = options["manual_plan"]
            check(rows[0]["payload"]["amended"] == offers["manual_plan"], "人工改案与事件不一致")
        if run["decision_mode"] == "vote":
            check(len(vote_tasks) == 3, "缺少投票节点")
            votes.update(model_result(task)["preferred"] for task in vote_tasks)
            check(votes[choice["option_id"]] >= 2 and choice["operator"] == "agent-vote", "多数票不符")
        elif run["decision_mode"] == "rule":
            check(choice["option_id"] == assessment["preferred"] and choice["operator"] == "model-review", "未采用推荐")
    elif single:
        check(decision["operator"] == "single" and decision["option_id"] == "domain_plan" and not vote_tasks,
              "单方案交付引入了额外裁决")
    else:
        check(decision["operator"] == "consensus" and decision["option_id"] == assessment["preferred"], "一致方案未采用")
        check(not vote_tasks or all(latest(t)["content"].get("skipped") for t in vote_tasks), "一致时仍投票")
    report = max((a for a in reports if a["artifact_id"] == "TestReport"), key=lambda a: a["version"])["content"]
    check(report["ok"] and report == latest("quality")["content"], "交付验收未通过或报告不一致")
    selected = offers[decision["option_id"]]
    design = latest("design")["content"]
    if "case_comparison" in snapshot or (not single and (snapshot["scene"].get("delivery") or {}).get("experience")):
        from runpy import run_path
        comparison = run_path(str(Path(__file__).resolve().parents[1] / "agents/app/case_charts.py"))
        check(not single and all("public" in latest(key)["visibility"] for key in (*proposals, *vote_tasks)),
              "应用不得使用非公开提案或投票")
        record = comparison["comparison_record"](decision, offers, list(votes.elements()))
        check(record == snapshot.get("case_comparison"), "应用中展示的提案、选票或裁决与回放不符")
        check("proposal-comparison" in report["domain_checks"], "提案对照缺少浏览器验收")
    if design.get("charts") or "analysis_charts" in snapshot:
        from runpy import run_path
        # This locally installed module is pure, and runs no archived code.
        chart = run_path(str(Path(__file__).resolve().parents[1] / "agents/app/case_charts.py"))
        expected_charts = chart["compile_charts"](chart["chart_axes"](snapshot), design.get("charts"))
        check(expected_charts == snapshot.get("analysis_charts"), "图表与固定快照复算不符")
        check("designer-charts" in report["domain_checks"], "专题分析缺少浏览器验收")
        raw = {k:design[k] for k in ("design","interactions","charts")}
        proof = sha256(json.dumps(raw,ensure_ascii=False,sort_keys=True,separators=(",",":")).encode()).hexdigest()
        results = [e["payload"] for e in events if e["type"]=="model_response" and e["payload"].get("task_id")=="design"
                   and e["actor"]==latest("design")["producer"] and e["payload"].get("http_status")==200]
        check(results and results[-1].get("result_sha256")==proof, "专题分析与架构 Agent 的真实响应摘要不一致")
    if binding and "validation" in run:
        expected = {"function": binding, "option_id": decision["option_id"], "scene_revision": run["scene_revision"],
                    "sha256": manifest["files"]["index.html"]}
        delivery = {"function": binding, "inputs": prepared[0]["inputs"],
                    "scene_revision": run["scene_revision"], "candidate": selected}
        if snapshot["scene"].get("kind") == "resource-dispatch":
            # Rebuild with the installed, trusted operator only. Nothing in
            # the downloaded replay (including published extensions) runs here.
            from runpy import run_path
            source = Path(__file__).resolve().parents[1] / "ontology/functions/dispatch.py"
            base = (agent.get("function_definition") or {}).get("base_function") or binding
            check(base == {"code": "dispatch", "revision": sha256(source.read_bytes()).hexdigest()},
                  "请使用交付时对应版本的本体分配函数复核")
            operator = run_path(str(source))["dispatch"]
            args = delivery["inputs"]
            compiled = operator(snapshot, {**args, "operation": "prepare"})["result"]
            delivery["network"] = compiled["network"]
            for key in proposals:
                if not agent.get("function_definition"):
                    trial = operator(snapshot, {**args, "operation": "validate", "proposal": offers[key]})["result"]
                    check(all(offers[key].get(k) == value for k, value in trial.items()), "提案与本体独立复算不一致")
                if ref := offers[key].get("assignment_ref"):
                    check(compiled["mapping_choices"].get(ref, {}).get("assignments") == offers[key]["assignments"],
                          "方案引用与固定场景独立核算不符")
            computed = operator(snapshot, {**args, "operation": "validate", "proposal": selected})["result"]
            check(all(selected.get(k) == v for k,v in computed.items()), "交付分配明细或指标与独立复算不一致")
        if definition := agent.get("function_definition"):
            names = {obj["id"]: obj.get("name") or obj["id"] for obj in snapshot["objects"]}
            controls = []
            for field in definition.get("input_fields", []):
                key = field["code"]
                if key not in delivery["inputs"] or field.get("hidden"):
                    continue
                value = delivery["inputs"][key]
                if field["type"] == "object":
                    value = names.get(value, value)
                elif field["type"] == "object_list":
                    value = "、".join(names.get(item, item) for item in value) or "无"
                controls.append({"code": key, "label": field.get("label") or key, "value": value})
            delivery["custom"] = {"name": definition["name"], "version": definition["version"], "inputs": controls}
        check(snapshot.get("verified_delivery") == delivery, "应用未采用核验后的候选方案或自定义条件")
        if key := contract.get("snapshot_key"):
            check(all(snapshot[key].get(k) == v for k,v in selected.items()), "场景快照未采用最终方案")
        observed = report.get("observed") or {}
        if "assignments" in selected:
            check(observed.get("assignments") == selected["assignments"], "浏览器展示名单与采用方案不一致")
        verified = [e for e in events if e["type"] == "delivery_verified"]
        actual = verified[-1]["payload"] if verified else {}
        evidence = {key:value for key,value in actual.items() if key != "task_id"}
        check(actual.get("task_id") in (None, "quality") and evidence == report.get("verification") == expected,
              "缺少交付复算证据")

        def check_validation(task, before, fields):
            results = [e for e in events if e["type"] == "mcp_result" and e["payload"].get("task_id") == task
                       and e["payload"].get("tool") == "ontology_run_function" and e["seq"] < before]
            check(results and results[-1]["payload"]["ok"], f"{task} 核验工具未成功执行")
            result = results[-1]["payload"]
            calls = [e for e in events if e["type"] == "mcp_call" and e["payload"].get("call_id") == result["call_id"]]
            check(len(calls) == 1 and calls[0]["seq"] < results[-1]["seq"], "缺少交付核验请求")
            request = calls[0]["payload"]["arguments"]
            check(request["scene_id"] == run["scene_id"] and request["revision"] == run["scene_revision"], "复算场景版本不符")
            proposal = {k: selected[k] for k in PROPOSAL_FIELDS if k in selected}
            for key in fields:
                check(key in observed and key not in proposal, "缺少独立验收字段")
                proposal[key] = observed[key]
            check(request["arguments"] == {**prepared[0]["inputs"], "operation":"validate", "proposal":proposal},
                  "交付核验没有使用实际方案或观察结果")
            check(result["result"]["function"] == binding and not result["result"].get("violation")
                  and result["result"]["result"] == derived_fields(selected), "交付复算结果不符")

        if decision["option_id"] == "manual_plan":
            check_validation("amendment", rows[0]["seq"], [])
        fields = contract.get("delivery_fields", [])
        if "contract" not in prepared[0] and "candidate_ids" in observed:
            fields = ["candidate_ids"]
        check_validation("quality", verified[-1]["seq"], fields)
    if "assignments" in selected and "shelter_decision" in snapshot:
        actual = snapshot["shelter_decision"]
        check(actual["id"] == decision["option_id"] and actual["assignments"] == selected["assignments"], "交付名单与选定方案不符")
        check(actual["served"] == report["assigned_people"] == selected["served"], "安置总数不符")
    return {"run_id": run["id"], "scene": run["scene_id"], "operator": decision["operator"],
            "chosen": decision["option_id"], "votes": dict(votes), "served": selected.get("served"),
            "function": binding, "verified_model_outputs": verified_outputs}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path, nargs="?", default=Path(__file__).resolve().parents[1] / "examples")
    root = parser.parse_args().root
    folders = [root] if (root / "run-manifest.json").is_file() else sorted(p.parent for p in root.glob("*/*/run-manifest.json"))
    check(folders, "目录下没有可验收的协商回放")
    reports = [verify(path) for path in folders]
    check(any("verified_model_outputs" in r for r in reports), "没有可核验的提案，请使用 verify_delivery.py 复核普通任务")
    print(json.dumps({"runs": reports}, ensure_ascii=False, indent=2))
