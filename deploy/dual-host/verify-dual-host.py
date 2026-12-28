"""Run no-model dual-host acceptance inside the coordinator container.

Usage: docker compose exec coordinator .venv/bin/python \
  deploy/dual-host/verify-dual-host.py

This proves two independent Agent runtimes, not two physical hosts. For a
physical deployment, run the same image and scripts on two machines and retain
the infrastructure inventory beside this report.
"""
import asyncio
from datetime import datetime, timezone
from hashlib import sha256
import json
import os
from pathlib import Path
import sys

import httpx

COORDINATOR = "http://127.0.0.1:" + str(int(os.environ.get("CHECK_COORDINATOR_PORT", "18082")))
PLATFORM = Path(__file__).resolve().parents[2]
sys.path.insert(0,str(PLATFORM / "agents"))
from app import settings  # noqa: E402
from app.delivery_protocol import AGENT_TARGET, DISPATCH_TOKEN, local_auth, prepare_workspace  # noqa: E402
from app.main import runtime  # noqa: E402


def make_run(requirement):
    store = runtime.store
    agents = runtime.registry.members(store.record("team","team-shelter-allocation")["agent_ids"])
    config = {"team_snapshot":{"agents":agents}, "scene_revision":"dual-host-check-v1",
              "scene_id":"dual-host-check", "scene_kind":"shelter-allocation", "scene_name":"双机部署验收"}
    rid = store.create_run("dual-host-check",requirement,"human",config)
    full = runtime.plan("shelter-allocation",requirement,agents)
    task = next(task for task in full["tasks"] if task["task_id"] == "sources")
    store.update_run(rid,plan={"tasks":[task]},status="running")
    prepare_workspace(settings.RUNS/rid/"workspace",{"sources":[{"id":"dual-host-source","name":"双机验收公告"}]})
    return rid,task


def assignment(rid,task,message_id):
    return {"jsonrpc":"2.0","id":message_id,"method":"message/send","params":{"message":{
        "messageId":message_id,"kind":"message","role":"user","parts":[{"kind":"text","text":task["name"]}],
        "metadata":{"runId":rid,"taskId":task["task_id"],"attempt":1}}}}


async def main():
    if settings.WORKER_MODE != "coordinator":
        raise RuntimeError("必须在双机主控端容器中执行")
    store = runtime.store
    auth = local_auth()
    headers = {"X-Agent-Dispatch":DISPATCH_TOKEN}
    report = {"format":"dual-host-verification/v1","started_at":datetime.now(timezone.utc).isoformat(),
              "scope":"two independent Agent runtimes; physical host identity is not asserted",
              "coordinator_url":COORDINATOR,"worker_url":AGENT_TARGET,"checks":{},"runs":{}}
    worker_replays = {}
    async with httpx.AsyncClient(timeout=45,auth=auth,trust_env=False) as client:
        coordinator_health = (await client.get(COORDINATOR + "/health")).json()
        worker_health = (await client.get(AGENT_TARGET+"/health")).json()
        assert coordinator_health["worker_mode"] == "coordinator"
        assert worker_health["worker_mode"] == "worker"
        assert coordinator_health["worker_id"] != worker_health["worker_id"]
        report["worker"] = worker_health

        rid,task = make_run("双机正常任务验收")
        async with httpx.AsyncClient(base_url=AGENT_TARGET,timeout=45,auth=auth,trust_env=False) as worker:
            await runtime.send(worker,rid,task)
        state = store.task_state(rid,"sources")
        assert state["status"] == "completed" and state["remote_sync"]["worker_id"] == worker_health["worker_id"]
        assert store.latest_artifact(rid,"sources")["content"]["sources"][0]["id"] == "dual-host-source"
        report["runs"]["completed"] = rid
        report["checks"]["independent_execution_and_result_sync"] = True

        pause_id,pause_task = make_run("双机暂停恢复验收")
        store.artifact(pause_id,"BuildArtifact",{"ok":True,"demo_url":"/dual-host-check",
                       "source_revision":"dual-host-test"},"tester",["public"])
        envelope = assignment(pause_id,pause_task,"dual-host-pause")
        card = await client.get(f"{AGENT_TARGET}/a2a/{pause_task['agent_id']}/.well-known/agent-card.json",
                                params={"run_id":pause_id})
        card.raise_for_status()
        sent = await client.post(f"{AGENT_TARGET}/a2a/{pause_task['agent_id']}",json=envelope,headers=headers)
        assert sent.json()["result"]["status"]["state"] == "submitted"
        paused = await client.post(f"{COORDINATOR}/api/agent/runs/{pause_id}/pause")
        paused.raise_for_status()
        remote = await client.post(f"{AGENT_TARGET}/a2a/{pause_task['agent_id']}",json={
            "jsonrpc":"2.0","id":"paused","method":"tasks/get","params":{"id":pause_id+":sources:1"}})
        assert remote.json()["result"]["metadata"] == {"runStatus":"paused","executionState":"paused"}
        resumed = await client.post(f"{COORDINATOR}/api/agent/runs/{pause_id}/resume")
        resumed.raise_for_status()
        for _ in range(150):
            if store.run_status(pause_id) == "completed":
                break
            await asyncio.sleep(0.1)
        assert store.run_status(pause_id) == "completed"
        report["runs"]["paused_resumed"] = pause_id
        report["checks"]["pause_resume_and_a2a_metadata"] = True

        cancel_id,cancel_task = make_run("双机取消验收")
        card = await client.get(f"{AGENT_TARGET}/a2a/{cancel_task['agent_id']}/.well-known/agent-card.json",
                                params={"run_id":cancel_id})
        card.raise_for_status()
        sent = await client.post(f"{AGENT_TARGET}/a2a/{cancel_task['agent_id']}",
                                 json=assignment(cancel_id,cancel_task,"dual-host-cancel"),headers=headers)
        assert sent.json()["result"]["status"]["state"] == "submitted"
        cancelled = await client.post(f"{COORDINATOR}/api/agent/runs/{cancel_id}/cancel",
                                      params={"reason":"双机部署取消验收"})
        cancelled.raise_for_status()
        remote = await client.post(f"{AGENT_TARGET}/a2a/{cancel_task['agent_id']}",json={
            "jsonrpc":"2.0","id":"cancelled","method":"tasks/get","params":{"id":cancel_id+":sources:1"}})
        assert remote.json()["result"]["metadata"]["runStatus"] == "cancelled"
        report["runs"]["cancelled"] = cancel_id
        report["checks"]["coordinator_cancellation_propagates"] = True

        for name,rid in report["runs"].items():
            response = await client.get(f"{AGENT_TARGET}/api/agent/runs/{rid}/replay")
            response.raise_for_status()
            replay = response.json()
            assert replay["manifest"]["run_id"] == rid and replay["run"]["id"] == rid
            worker_replays[name] = replay

    output = settings.EVIDENCE / "dual-host" / datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S-%f")
    output.mkdir(parents=True,exist_ok=False)
    files = {}
    for name,rid in report["runs"].items():
        path = output / f"{name}-replay.json"
        path.write_text(json.dumps(store.export_replay(rid),ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
        files[path.name] = sha256(path.read_bytes()).hexdigest()
        worker_path = output / f"{name}-worker-replay.json"
        worker_path.write_text(json.dumps(worker_replays[name],ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
        files[worker_path.name] = sha256(worker_path.read_bytes()).hexdigest()
    report["completed_at"] = datetime.now(timezone.utc).isoformat()
    report["ok"] = all(report["checks"].values()) and len(report["checks"]) == 3
    path = output / "verification.json"
    path.write_text(json.dumps(report,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    files[path.name] = sha256(path.read_bytes()).hexdigest()
    (output / "SHA256SUMS.json").write_text(json.dumps(files,indent=2)+"\n",encoding="utf-8")
    print(json.dumps({"ok":report["ok"],"evidence":str(output),"runs":report["runs"]},ensure_ascii=False,indent=2))


if __name__ == "__main__":
    asyncio.run(main())
