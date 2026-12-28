"""Check one persisted set of deliveries using a separate protocol client."""

import argparse
import json
from pathlib import Path
import sys
from uuid import uuid4

import httpx

PLATFORM = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PLATFORM / "scripts"))
from public_delivery import config, call, json_result  # noqa: E402
from verify_delivery import ID, check, public_text, read_case, verify_case  # noqa: E402

def rpc(client, path, method, params=None, protocol=None, notify=False):
    request = {"jsonrpc": "2.0", "method": method}
    if not notify:
        request["id"] = uuid4().hex
    if params is not None:
        request["params"] = params
    headers = {"Accept": "application/json, text/event-stream"}
    if protocol:
        headers["MCP-Protocol-Version"] = protocol
    response = call(client, "POST", path, headers=headers, json=request)
    if notify:
        return None
    result = response.json()
    check(result.get("id") == request["id"] and "result" in result, f"{method} 未返回匹配的 JSON-RPC 结果")
    return result["result"]


def discover(client):
    init = rpc(client, "/mcp", "initialize", {
        "protocolVersion": "2025-06-18", "capabilities": {},
        "clientInfo": {"name": "public-acceptance", "version": "1.0"},
    })
    revision = init["protocolVersion"]
    rpc(client, "/mcp", "notifications/initialized", protocol=revision, notify=True)
    tools = rpc(client, "/mcp", "tools/list", protocol=revision)["tools"]
    return revision, {tool["name"] for tool in tools}


def verify_delivery(client, onto, root, scene, run_id, mcp_version):
    check(ID.fullmatch(scene) and ID.fullmatch(run_id), "无效的任务标识")
    prefix = f"/api/agent/runs/{run_id}"
    run = json_result(call(client, "GET", prefix))
    files = read_case(root / scene / run_id)
    manifest = verify_case(files)
    check(run["status"] == "completed" and manifest["run_id"] == run_id and manifest["scene_id"] == scene
          and manifest["source_revision"] == run["source_revision"], "在线任务版本与导出不一致")
    replay = json.loads(files["replay.json"])
    live = json_result(call(client, "GET", prefix + "/replay"))
    check(all(live[k] == replay[k] for k in ("events", "artifacts", "conflicts", "run")), "在线记录已变化，请重新导出")
    check(call(client, "GET", prefix + "/demo").content == files["index.html"], "在线页面与离线页面不同")
    states = {s["task_id"]: s for s in run["task_states"]}
    remote_ids = {}
    for task in run["plan"]["tasks"]:
        task_id = task["task_id"]
        state = states[task_id]
        agent_path = "/a2a/" + task["agent_id"]
        card = json_result(call(client, "GET", agent_path + "/.well-known/agent-card.json", params={"run_id": run_id}))
        check(card["protocolVersion"] == "0.3.0" and any(task_id in s["tags"] for s in card["skills"]),
              f"{task_id} 的 Agent Card 未声明相应能力")
        remote_id = f"{run_id}:{task_id}:{state['attempt']}"
        remote = rpc(client, agent_path, "tasks/get", {"id": remote_id})
        check(remote["id"] == remote_id and remote["status"]["state"] == "completed"
              and remote["artifacts"][0]["parts"][0]["data"] == state["artifact_ref"], f"{task_id} 的 A2A 状态或产物错误")
        remote_ids[task_id] = remote_id

    snapshot = json_result(call(onto, "GET", f"/api/ontology/scenes/{scene}/snapshot", params={"revision": manifest["scene_revision"]}))
    metric = snapshot["metrics"][0]["id"]
    reply = rpc(onto, "/mcp", "tools/call", {"name": "ontology_query_metrics", "arguments": {
        "scene_id": run["scene_id"], "revision": manifest["scene_revision"], "metric_id": metric,
    }}, protocol=mcp_version)
    check(not reply.get("isError"), "本体 MCP 查询失败")
    value = json.loads(reply["content"][0]["text"])
    check(type(value["value"]) in (int, float) and value["engine"] == "cube", "指标引擎或返回值不符合预期")
    return {"run_id": run_id, "mcp_tools_called": manifest["mcp_tools"], "events": manifest["events"],
            "runtime_sha256": manifest["runtime_sha256"], "html_sha256": manifest["html_sha256"],
            "a2a_task": remote_ids["metrics"], "a2a_tasks": remote_ids, "metric": value}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("runs", nargs="+", metavar="RUN_ID")
    parser.add_argument("--root", type=Path, default=PLATFORM / "deliverables/public")
    parser.add_argument("--report", type=Path)
    args = parser.parse_args()
    if len(set(args.runs)) != len(args.runs) or not all(ID.fullmatch(k) for k in args.runs):
        parser.error("运行编号重复或格式不正确")
    env = config()
    auth = (env["DEMO_USERNAME"], env["DEMO_PASSWORD"]) if env.get("DEMO_PASSWORD") else None
    front = env.get("APP_PUBLIC_ORIGIN") or f"http://127.0.0.1:{env.get('WEB_PORT', '15173')}"
    ontology_url = env.get("ONTOLOGY_BASE") or f"http://127.0.0.1:{env.get('ONTOLOGY_PORT', '18081')}"
    with (
        httpx.Client(base_url=front, auth=auth, timeout=25, trust_env=False) as client,
        httpx.Client(base_url=ontology_url, timeout=25, trust_env=False) as onto,
    ):
        _, engineering_tools = discover(client)
        revision, ontology_tools = discover(onto)
        details = {}
        for run_id in args.runs:
            scene = json_result(call(client, "GET", f"/api/agent/runs/{run_id}"))["scene_id"]
            details[run_id] = verify_delivery(client, onto, args.root, scene, run_id, revision)
            check(set(details[run_id]["mcp_tools_called"]) <= engineering_tools | ontology_tools, "成功调用的工具未被发现")
    body = {"ok": True, "mcp_tools_discovered": sorted(engineering_tools | ontology_tools), "deliveries": details}
    output = json.dumps(body, ensure_ascii=False, indent=2) + "\n"
    public_text(output.encode(), "协议验收报告")
    if args.report:
        with args.report.open("x", encoding="utf-8") as stream:
            stream.write(output)
    print(output)


if __name__ == "__main__":
    main()
