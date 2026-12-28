"""Exercise pause, resume and decision routes via automated local-user HTTP requests."""
import argparse
import asyncio
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import socket
import sys

import httpx
import uvicorn

PLATFORM = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(PLATFORM/"scripts"),str(PLATFORM/"agents")]
from delivery_identity import runtime_sha256  # noqa: E402
from public_delivery import config, export  # noqa: E402


async def main(args):
    identity = runtime_sha256()
    if os.environ.get("WORKBENCH_RUNTIME_SHA256",identity) != identity:
        raise ValueError("运行源码指纹已变化，请冻结代码后重新开始")
    os.environ["WORKBENCH_RUNTIME_SHA256"] = identity
    env = config()
    for name in ("MODEL_BASE_URL","MODEL_NAME","MODEL_API_KEY","DEMO_USERNAME","DEMO_PASSWORD"):
        if env.get(name):
            os.environ.setdefault(name,env[name])
    os.environ["ONTOLOGY_BASE"] = env.get("ONTOLOGY_BASE") or "http://127.0.0.1:18081"
    args.output = args.output.resolve()
    args.output.mkdir(parents=True,exist_ok=False,mode=0o700)
    root = args.output/"workbench"
    os.environ.update(WORKBENCH_DB=str(root/"workbench.db"),RUNS_DIR=str(root),WORKER_MODE="standalone")
    auth = (env["DEMO_USERNAME"],env["DEMO_PASSWORD"]) if env.get("DEMO_USERNAME") and env.get("DEMO_PASSWORD") else None
    with socket.socket() as sock:
        sock.bind(("127.0.0.1",0))
        origin = f"http://127.0.0.1:{sock.getsockname()[1]}"
        os.environ.update(A2A_BASE_URL=origin,AGENT_INTERNAL_URL=origin)
        from app.main import app,runtime
        server = uvicorn.Server(uvicorn.Config(app,log_level="warning",access_log=False))
        handle = asyncio.create_task(server.serve(sockets=[sock]))
        records = {}
        try:
            while not server.started:
                if handle.done():
                    await handle
                    raise RuntimeError("无法启动隔离工作台")
                await asyncio.sleep(0.05)
            async with httpx.AsyncClient(base_url=origin,auth=auth,timeout=90,trust_env=False) as client:
                for scene in args.scene:
                    package = json.loads((PLATFORM / "data/scene-packages" / f"{scene}.json").read_bytes())
                    requirement = package["scene"]["delivery"]["requirement"]
                    attempts = []
                    for attempt in range(1,args.retry_attempts+1):
                        body = {"requirement":requirement,"decision_mode":"human","discuss":True,
                                "function_inputs":args.function_inputs}
                        created = await client.post(f"/api/agent/scenes/{scene}/runs",json=body)
                        created.raise_for_status()
                        rid = created.json()["id"]
                        print(scene,"local-user",rid,"attempt",attempt,flush=True)
                        action = {"run_id":rid,"scene_id":scene,"pause":False,"resume":False,"decision":False}
                        started = asyncio.get_running_loop().time()
                        last = None
                        while True:
                            if asyncio.get_running_loop().time()-started > args.timeout:
                                raise TimeoutError(f"{scene} {rid} 运行超时")
                            response = await client.get(f"/api/agent/runs/{rid}")
                            response.raise_for_status()
                            run = response.json()
                            status = run["status"]
                            if status != last:
                                print(scene,rid,status,flush=True)
                                last = status
                            if status == "running" and not action["pause"]:
                                paused = await client.post(f"/api/agent/runs/{rid}/pause",params={"operator":"local-user"})
                                paused.raise_for_status()
                                action["pause"] = True
                            if action["pause"] and not action["resume"] and status == "paused" and not runtime.busy(rid):
                                resumed = await client.post(f"/api/agent/runs/{rid}/resume",params={"operator":"local-user"})
                                resumed.raise_for_status()
                                action["resume"] = True
                            if status == "waiting_decision":
                                open_conflicts = [row for row in run["conflicts"] if row["status"] == "open"]
                                if not open_conflicts:
                                    raise RuntimeError("等待裁决但没有开放分歧")
                                conflict = open_conflicts[0]
                                mediation = next((a for a in run["artifacts"] if a["artifact_id"] == "mediation"),None)
                                preferred = (mediation or {}).get("content",{}).get("preferred")
                                options = {row["id"] for row in conflict["options"]}
                                option = preferred if preferred in options else conflict["options"][0]["id"]
                                decided = await client.post(f"/api/agent/runs/{rid}/conflicts/{conflict['id']}/decide",json={
                                    "option_id":option,
                                    "rationale":("自动化验收通过人工裁决接口选择架构师推荐的方案，继续交付。"
                                                 if preferred in options else
                                                 "自动化验收未找到有效推荐，通过人工裁决接口选择首个候选方案，继续交付。"),
                                    "operator":"local-user"})
                                decided.raise_for_status()
                                action.update(decision=True,conflict_id=conflict["id"],option_id=option)
                            if status in {"completed","failed","cancelled"}:
                                break
                            await asyncio.sleep(0.25)
                        attempts.append({**action,"status":status})
                        complete = (status == "completed" and action["pause"] and action["resume"]
                                    and (args.decision_scene != scene or action["decision"]))
                        if complete:
                            action["attempts"] = attempts
                            records[scene] = action
                            break
                        print(scene,rid,"未满足验收条件，保留原始记录后重试",flush=True)
                    if scene not in records:
                        raise RuntimeError(f"{scene} 在 {args.retry_attempts} 次真实尝试后仍未满足验收条件")
            if args.require_decision and not any(row["decision"] for row in records.values()):
                raise RuntimeError("本组没有产生人工裁决；请保留输出用于复盘，并以新目录重新运行，不能伪造 conflict_decided")
            def export_all():
                with httpx.Client(base_url=origin,auth=auth,timeout=60,trust_env=False) as sync_client:
                    for scene,action in records.items():
                        run = sync_client.get(f"/api/agent/runs/{action['run_id']}").json()
                        export(sync_client,run,scene,args.output/"cases")
            await asyncio.to_thread(export_all)
        finally:
            server.should_exit = True
            await handle
    for scene,action in records.items():
        replay = json.loads((args.output/"cases"/scene/action["run_id"]/"replay.json").read_text())
        actions = [{"seq":event["seq"],"type":event["type"],"actor":event["actor"]}
                   for event in replay["events"] if event["actor"] == "local-user"]
        kinds = {row["type"] for row in actions}
        if not {"run_paused","run_resumed"} <= kinds or (action["decision"] and "conflict_decided" not in kinds):
            raise RuntimeError(f"{scene} 导出的 local-user 事件不完整")
        action["local_user_events"] = actions
        action["events"] = len(replay["events"])
        action["runtime_sha256"] = identity
    report = {"format":"local-user-acceptance/v1","created_at":datetime.now(timezone.utc).isoformat(),
              "operation_channel":"Automated HTTP requests with operator=local-user. No manual input.",
              "require_decision":args.require_decision,
              "ok":any(row["decision"] for row in records.values()) or not args.require_decision,"runs":records}
    with args.report.open("x",encoding="utf-8") as stream:
        json.dump(report,stream,ensure_ascii=False,indent=2)
        stream.write("\n")
    print(json.dumps(report,ensure_ascii=False,indent=2),flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--scene",action="append",choices=("river-relief","bay-coldchain","supply-rubber"),default=[])
    parser.add_argument("--output",type=Path,required=True)
    parser.add_argument("--report",type=Path,required=True)
    parser.add_argument("--function-inputs",type=json.loads,default={})
    parser.add_argument("--require-decision",action="store_true")
    parser.add_argument("--decision-scene",choices=("river-relief","bay-coldchain","supply-rubber"),
                        help="Require a recorded decision through the local-user API in the selected final run for this scene")
    parser.add_argument("--retry-attempts",type=int,default=1,
                        help="Maximum real attempts per scene within the same isolated workbench")
    parser.add_argument("--timeout",type=int,default=1800)
    args = parser.parse_args()
    if not args.scene:
        args.scene = ["river-relief","bay-coldchain","supply-rubber"]
    if len(set(args.scene)) != len(args.scene) or (args.function_inputs and len(args.scene) != 1):
        parser.error("场景不可重复；现场条件只能用于单场景")
    if args.retry_attempts < 1 or (args.decision_scene and args.decision_scene not in args.scene):
        parser.error("重试次数必须为正数，裁决场景必须包含在本次验收中")
    if args.report.exists():
        parser.error("报告路径已存在")
    args.report.parent.mkdir(parents=True,exist_ok=True)
    asyncio.run(main(args))
