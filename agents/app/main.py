import asyncio
import json
import secrets
import uuid
import zipfile
from contextlib import asynccontextmanager
from io import BytesIO

import httpx
from a2a.compat.v0_3.types import AgentCard, CancelTaskRequest, GetTaskRequest, SendMessageRequest, Task
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse, Response

from . import settings
from .delivery_contract import AgentInput, RecommendationInput, Registry, TeamInput, TOOLS, describe_agent
from .delivery_protocol import (AUTH_PASSWORD, AUTH_USER, DISPATCH_TOKEN, PROTO_VERSION, SOURCE_README,
                                PublicTools, std_error, std_result, tool_cards)
from .delivery_runtime import DeliveryRuntime
from .discussion import with_placement_changes
from .model_api import model_routes
from .function_suggestions import suggestion_routes
from .model_profiles import ModelProfiles
from .prompt_templates import TEMPLATE_CATALOG
from .remote_worker import (control_remote, coordinator_bundle, dispatch_headers,
                            materialize_remote_run, retry_remote_control, worker_result)
from .schemas import DecisionInput, RunCreate, Recalculation, Operator, AdjustmentPreview
from .ontology_functions import FunctionUnavailable
from .conversation import submit
from .schemas import ConversationInput
from .store import ConversationConflict, Store
from .case_assistant import application_routes

store = Store()
model_profiles = ModelProfiles(store)
registry = Registry(store)
tools = PublicTools(store)
runtime = DeliveryRuntime(store,registry,tools,model_profiles=model_profiles)
background = set()


def schedule(coro):
    task = asyncio.create_task(coro)
    background.add(task)
    task.add_done_callback(background.discard)


async def coordinate_remote(run_id, command, operator):
    record = await control_remote(runtime, run_id, command, operator)
    return {"status":record["status"], "command":command, "control_id":record.get("control_id")}


async def resume_after_remote(run_id, control_id):
    await retry_remote_control(runtime, control_id)
    record = store.record("remote_control", control_id)
    if (record or {}).get("status") == "delivered" and store.run_status(run_id) == "queued" and not runtime.busy(run_id):
        schedule(runtime.start(run_id))


@asynccontextmanager
async def lifespan(_app):
    model_profiles.seed()
    registry.seed()
    for pending in store.records("remote_control"):
        if pending.get("status") == "pending":
            schedule(retry_remote_control(runtime, pending["control_id"]))
    for interrupted in store.list_runs():
        if interrupted["status"] in {"queued","running","testing","rework_required"}:
            store.update_run(interrupted["id"],status="paused")
            store.event(interrupted["id"],"run_interrupted","platform",{"reason":"service restarted; resume from completed tasks"})
    try:
        yield
    finally:
        runtime.prompt_recorder.cancel()


app = FastAPI(title="OpenOntologyAgent · 本体驱动的多 Agent 研发工作台",version="2.0.0",lifespan=lifespan)
app.include_router(model_routes(model_profiles))
app.include_router(suggestion_routes(runtime, model_profiles))
app.include_router(application_routes(store, model_profiles))


@app.middleware("http")
async def authenticate(request: Request, call_next):
    if AUTH_USER and AUTH_PASSWORD and request.url.path != "/health":
        import base64
        header = request.headers.get("Authorization","")
        try:
            scheme, credentials = header.split(" ",1)
            decoded = base64.b64decode(credentials,validate=True)
            expected = f"{AUTH_USER}:{AUTH_PASSWORD}".encode()
            if scheme.casefold() != "basic" or not secrets.compare_digest(decoded,expected):
                raise ValueError
        except ValueError:
            # 前端自定义登录页需要读取 401 并展示行内错误；不返回 WWW-Authenticate，
            # 避免 Chromium 将探测请求升级为浏览器级 Basic Auth 挑战。
            return Response("请使用工作台账号登录",status_code=401)
    return await call_next(request)


def error_response(exc):
    if isinstance(exc,KeyError):
        return HTTPException(404,str(exc.args[0]))
    if isinstance(exc,ValueError):
        return HTTPException(422,str(exc))
    if isinstance(exc,httpx.HTTPError):
        return HTTPException(502,"本体服务暂时无法完成请求")
    return HTTPException(500,"无法完成请求")


def get_run(run_id):
    try:
        return store.get_run(run_id)
    except KeyError as exc:
        raise error_response(exc) from exc


def require_dispatch(request):
    if not secrets.compare_digest(request.headers.get("X-Agent-Dispatch",""),DISPATCH_TOKEN):
        raise HTTPException(403,"需要主控端调度凭据")


@app.get("/api/agent/worker/runs/{run_id}/bundle")
def worker_bundle(run_id: str, request: Request):
    require_dispatch(request)
    if settings.WORKER_MODE != "coordinator":
        raise HTTPException(404,"当前服务不是双机主控端")
    try:
        return coordinator_bundle(runtime,run_id)
    except KeyError as exc:
        raise error_response(exc) from exc


@app.get("/api/agent/worker/runs/{run_id}/result")
def remote_result(run_id: str, task_id: str, attempt: int, request: Request):
    require_dispatch(request)
    if settings.WORKER_MODE != "worker":
        raise HTTPException(404,"当前服务不是双机工作端")
    try:
        return worker_result(runtime,run_id,task_id,attempt)
    except KeyError as exc:
        raise error_response(exc) from exc


@app.post("/api/agent/worker/runs/{run_id}/{command}")
async def remote_control(run_id: str, command: str, request: Request, body: dict | None = None):
    require_dispatch(request)
    if settings.WORKER_MODE != "worker" or command not in {"pause","resume","cancel"}:
        raise HTTPException(404,"工作端控制接口不存在")
    run = get_run(run_id)
    operator = str((body or {}).get("operator") or "remote-coordinator")[:64]
    actor = "remote-coordinator"
    try:
        if command == "cancel":
            return runtime.cancel_run(run_id,operator=actor,reason="主控端取消任务")
        if command == "pause":
            if run["status"] == "paused":
                return {"ok":True, "idempotent":True}
            if run["status"] not in {"queued","running","testing"}:
                raise ValueError("仅运行中的任务可以暂停")
            store.update_run(run_id,status="paused")
            runtime.prompt_recorder.cancel(run_id)
        elif run["status"] == "paused":
            store.update_run(run_id,status="running")
        elif run["status"] == "running":
            return {"ok":True, "idempotent":True}
        else:
            raise ValueError("工作端任务不在暂停状态")
        store.event(run_id,"run_"+command,actor,{"operator":operator})
        return {"ok":True}
    except ValueError as exc:
        raise HTTPException(409,str(exc)) from exc


@app.get("/health")
def health():
    return {"status":"ok","service":"agent-py","storage":"sqlite",
            "model":model_profiles.default_ref()["model_name"],"protocols":{"mcp":PROTO_VERSION,"a2a":"0.3"},
            "worker_mode":settings.WORKER_MODE,"worker_id":settings.WORKER_ID}


@app.get("/api/agent/scenes")
async def scenes():
    try:
        async with httpx.AsyncClient(base_url=settings.ONTOLOGY_BASE,timeout=25,trust_env=False) as client:
            response = await client.get("/api/ontology/scenes")
            response.raise_for_status()
            return response.json()["data"]
    except httpx.HTTPError as exc:
        raise error_response(exc) from exc


@app.get("/api/agent/agents")
def agents():
    return registry.agents()


@app.get("/api/agent/tools")
def tool_list():
    return [{"name":name,"description":description} for name,description in TOOLS.items()]


@app.get("/api/agent/prompt-templates")
def prompt_template_catalog():
    return TEMPLATE_CATALOG


@app.post("/api/agent/agents")
def add_agent(body: AgentInput):
    try:
        return registry.save_agent(body.id,body,create=True)
    except (KeyError,ValueError) as exc:
        raise error_response(exc) from exc


@app.put("/api/agent/agents/{agent_id}")
def edit_agent(agent_id: str, body: AgentInput):
    try:
        return registry.save_agent(agent_id,body,create=False)
    except (KeyError,ValueError) as exc:
        raise error_response(exc) from exc


@app.get("/api/agent/teams")
def teams():
    return registry.teams()


@app.post("/api/agent/teams")
def add_team(body: TeamInput):
    try:
        return registry.save_team(body.id,body,create=True)
    except (KeyError,ValueError) as exc:
        raise error_response(exc) from exc


@app.put("/api/agent/teams/{team_id}")
def edit_team(team_id: str, body: TeamInput):
    try:
        return registry.save_team(team_id,body,create=False)
    except (KeyError,ValueError) as exc:
        raise error_response(exc) from exc


@app.post("/api/agent/scenes/{scene_id}/recommend-team")
async def recommend_team(scene_id: str, body: RecommendationInput):
    try:
        scene = (await runtime.get_snapshot(scene_id,body.scene_revision))["scene"]
        _, candidates = registry.resolve_team(scene, body.team_id, body.team_version, body.agent_ids, body.team_source)
        return registry.recommend((scene.get("delivery") or {}).get("specialty") or scene.get("kind",scene_id), body.requirement, candidates)
    except (KeyError,ValueError,httpx.HTTPError) as exc:
        raise error_response(exc) from exc


@app.get("/api/agent/config/{scene_id}")
async def agent_config(scene_id: str):
    try:
        scene = (await runtime.get_snapshot(scene_id))["scene"]
        profile = model_profiles.default_ref()
        return {"scene":scene,"agents":registry.scene_agents(scene),"model":{"name":profile["model_name"], "profile":profile}}
    except (KeyError,ValueError,httpx.HTTPError) as exc:
        raise error_response(exc) from exc


@app.post("/api/agent/scenes/{scene_id}/runs")
async def create_run(scene_id: str,body: RunCreate):
    try:
        run_id = await runtime.create(scene_id,body)
    except (KeyError,ValueError,httpx.HTTPError) as exc:
        raise error_response(exc) from exc
    schedule(runtime.start(run_id))
    return store.get_run(run_id)


@app.get("/api/agent/runs")
def runs():
    return [{**run, "pending_model_requests": runtime.prompt_recorder.pending_ids(run["id"])}
            for run in store.list_runs()]


@app.get("/api/agent/runs/{run_id}/conversation")
def conversation(run_id: str):
    try:
        store.run_status(run_id)
        return {"turns": store.conversation(run_id)}
    except KeyError as exc:
        raise error_response(exc) from exc


@app.post("/api/agent/runs/{run_id}/conversation")
async def new_turn(run_id: str, body: ConversationInput):
    try:
        return await submit(runtime, run_id, body, schedule)
    except ConversationConflict as exc:
        raise HTTPException(409, str(exc)) from exc
    except (KeyError, ValueError, httpx.HTTPError) as exc:
        raise error_response(exc) from exc


@app.post("/api/agent/runs/{run_id}/recalculate")
async def recalculate(run_id: str, body: Recalculation):
    try:
        new_id = await runtime.recalculate(run_id, body)
    except (KeyError, ValueError, httpx.HTTPError) as exc:
        raise error_response(exc) from exc
    schedule(runtime.start(new_id))
    return store.get_run(new_id)


@app.get("/api/agent/runs/{run_id}")
def run_detail(run_id: str):
    run = get_run(run_id)
    artifacts = store.artifacts(run_id)
    if "team_snapshot" in run:
        artifacts = [artifact for artifact in artifacts if "public" in artifact["visibility"]]
    return {**run,"artifacts":artifacts,"conflicts":describe_conflicts(run_id, store.conflicts(run_id)),
            "pending_model_requests":runtime.prompt_recorder.pending_ids(run_id)}


def describe_conflicts(run_id, conflicts):
    if not conflicts:
        return conflicts
    config = store.record("run_config", run_id) or {}
    placement = config.get("placement")
    if not placement and config.get("function_contract", {}).get("mapping"):
        for item in conflicts:
            if item["status"] != "superseded":
                assessment = store.latest_artifact(run_id, "mediation")
                if assessment and "changes" in assessment["content"]:
                    item["changes"] = assessment["content"]["changes"]
    # Older runs recorded site IDs only. Use their own snapshot, never today's scene.
    if placement and any("name" not in site for site in placement["sites"].values()):
        try:
            source = settings.RUNS / run_id / "workspace/data/snapshot.json"
            snapshot = json.loads(source.read_text(encoding="utf-8"))
            if snapshot["scene"]["revision"] == config["scene_revision"]:
                for row in snapshot["objects"]:
                    if row["type"] == "shelter" and row["id"] in placement["sites"]:
                        placement["sites"][row["id"]]["name"] = row["name"]
        except (OSError, ValueError, KeyError, TypeError):
            pass  # Archived workspaces may no longer have a snapshot. Keep the ID.
    return with_placement_changes(conflicts, placement)


@app.post("/api/agent/runs/{run_id}/model-requests/{request_id}/send")
def send_model_request(run_id: str, request_id: str):
    try:
        runtime.prompt_recorder.approve(run_id, request_id)
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from exc
    return {"ok": True}


@app.get("/api/agent/runs/{run_id}/events")
def events(run_id: str):
    get_run(run_id)
    return store.events(run_id)


@app.post("/api/agent/runs/{run_id}/conflicts/{conflict_id}/preview")
async def preview_adjustment(run_id: str, conflict_id: str, body: AdjustmentPreview):
    run = get_run(run_id)
    if run["status"] != "waiting_decision":
        raise HTTPException(409, "当前无需裁决")
    try:
        plan = await runtime.check_adjustment(run, conflict_id, body)
    except FunctionUnavailable as exc:
        raise HTTPException(503, str(exc)) from exc
    except (KeyError, ValueError) as exc:
        raise error_response(exc) from exc
    return {k:plan[k] for k in ("verified", "served", "summary", "waiting") if k in plan}


@app.post("/api/agent/runs/{run_id}/conflicts/{conflict_id}/decide")
async def decide(run_id: str,conflict_id: str,body: DecisionInput):
    run = get_run(run_id)
    if run["status"] != "waiting_decision":
        raise HTTPException(409,"当前无需裁决")
    try:
        await runtime.resolve(run,conflict_id,body)
    except FunctionUnavailable as exc:
        raise HTTPException(503, str(exc)) from exc
    except (KeyError,ValueError) as exc:
        raise error_response(exc) from exc
    schedule(runtime.start(run_id))
    return {"ok":True}


@app.post("/api/agent/runs/{run_id}/cancel")
async def cancel(run_id: str, operator: Operator = "local-user", reason: str = ""):
    get_run(run_id)
    try:
        result = runtime.cancel_run(run_id,operator=operator,reason=reason)
        remote = await coordinate_remote(run_id,"cancel",operator)
        if remote["status"] == "pending":
            schedule(retry_remote_control(runtime, remote["control_id"]))
        return {**result, "remote_control":remote}
    except ValueError as exc:
        raise HTTPException(409,str(exc)) from exc


@app.post("/api/agent/runs/{run_id}/pause")
async def pause(run_id: str, operator: Operator = "local-user"):
    run = get_run(run_id)
    if run["status"] not in {"queued","running","testing"}:
        raise HTTPException(409,"仅运行中的任务可以暂停")
    store.update_run(run_id,status="paused")
    runtime.prompt_recorder.cancel(run_id)
    store.event(run_id,"run_paused",operator,{})
    remote = await coordinate_remote(run_id,"pause",operator)
    if remote["status"] == "pending":
        schedule(retry_remote_control(runtime, remote["control_id"]))
    return {"ok":True, "remote_control":remote}


@app.post("/api/agent/runs/{run_id}/resume")
async def resume(run_id: str, operator: Operator = "local-user"):
    run = get_run(run_id)
    if run["status"] != "paused" or runtime.busy(run_id) or not store.record("run_config",run_id):
        raise HTTPException(409,"应等待在途工作结束后恢复暂停的任务")
    try:
        runtime.check_resume(run_id)
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from exc
    store.update_run(run_id,status="queued")
    store.event(run_id,"run_resumed",operator,{})
    remote = await coordinate_remote(run_id,"resume",operator)
    if remote["status"] in {"delivered", "local"}:
        schedule(runtime.start(run_id))
    else:
        schedule(resume_after_remote(run_id, remote["control_id"]))
    return {"ok":True, "remote_control":remote}


@app.post("/api/agent/runs/{run_id}/retry")
async def retry(run_id: str):
    run = get_run(run_id)
    if run["status"] != "failed" or runtime.busy(run_id) or not store.record("run_config",run_id):
        raise HTTPException(409,"当前任务无法重试")
    try:
        runtime.check_resume(run_id)
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from exc
    store.update_run(run_id,status="queued",error=None)
    store.event(run_id,"run_retried","local-user",{})
    schedule(runtime.start(run_id))
    return {"ok":True}


@app.post("/api/agent/runs/{run_id}/tasks/{task_id}/redo")
async def redo(run_id: str,task_id: str,operator: Operator="local-user"):
    try:
        runtime.redo(run_id,task_id,operator)
    except (KeyError,ValueError) as exc:
        raise error_response(exc) from exc
    schedule(runtime.start(run_id))
    return {"ok":True}


@app.get("/api/agent/runs/{run_id}/replay")
def replay(run_id: str):
    get_run(run_id)
    content = store.export_replay(run_id)
    content["conflicts"] = describe_conflicts(run_id, content["conflicts"])
    if "team_snapshot" in content["run"]:
        content["artifacts"] = [artifact for artifact in content["artifacts"] if "public" in artifact["visibility"]]
    return content


@app.get("/api/agent/runs/{run_id}/replay/download")
def replay_download(run_id: str):
    content = replay(run_id)
    return Response(json.dumps(content,ensure_ascii=False,indent=2),media_type="application/json",
                    headers={"Content-Disposition":f'attachment; filename="{run_id}-replay.json"'})


@app.get("/api/agent/runs/{run_id}/source/download")
def source_download(run_id: str):
    run = get_run(run_id)
    root = settings.RUNS / run_id / "workspace"
    html = root / "dist/index.html"
    if (run["status"] != "completed" or not html.is_file()
            or html.is_symlink() or html.parent.is_symlink()):
        raise HTTPException(404,"可验收的应用尚未生成")
    blob = BytesIO()
    with zipfile.ZipFile(blob,"w",zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("README.md", SOURCE_README)
        archive.write(html, "dist/index.html")
        for path in sorted(root.rglob("*")):
            relative = path.relative_to(root)
            if path.is_file() and not path.is_symlink() and not set(relative.parts)&{"node_modules","dist","__pycache__",".pytest_cache",".vite"}:
                if relative.as_posix() == "README.md":
                    # Retain the README bytes used to compute this run's source revision.
                    original = path.read_bytes()
                    if original != SOURCE_README:
                        archive.writestr("evidence/source-README.md", original)
                else:
                    archive.write(path,relative)
    return Response(blob.getvalue(),media_type="application/zip",
                    headers={"Content-Disposition":f'attachment; filename="{run_id}-source.zip"'})


CDN_HOSTS = "https://cdn.jsdelivr.net https://unpkg.com https://cdnjs.cloudflare.com"
CSP = (f"sandbox allow-scripts allow-popups allow-popups-to-escape-sandbox; default-src 'none'; "
       f"script-src 'unsafe-inline'; style-src 'unsafe-inline' {CDN_HOSTS}; "
       f"font-src {CDN_HOSTS} data:; img-src data:; connect-src 'none'; form-action 'none'; base-uri 'none'")


@app.get("/api/agent/runs/{run_id}/demo")
@app.get("/demo/{run_id}/")
def demo(run_id: str):
    run = get_run(run_id)
    path = settings.RUNS / run_id / "workspace/dist/index.html"
    if run["status"] != "completed" or not path.is_file():
        raise HTTPException(404,"网页尚未完成验收")
    return FileResponse(path,media_type="text/html",headers={"Content-Security-Policy":CSP,"X-Content-Type-Options":"nosniff"})


@app.post("/api/agent/runs/{run_id}/demo/start")
async def start_demo(run_id: str):
    run = get_run(run_id)
    if run["status"] != "completed" or not run["demo_url"]:
        raise HTTPException(409,"网页尚未完成验收")
    return {"demo_url":run["demo_url"]}


def agent_definition(agent_id):
    agent = store.record("agent",agent_id)
    if not agent:
        raise HTTPException(404,"Agent 不存在")
    return agent


@app.get("/a2a/{agent_id}/.well-known/agent-card.json")
async def agent_card(agent_id: str, run_id: str | None = None):
    if run_id:
        if settings.WORKER_MODE == "worker":
            await materialize_remote_run(runtime,run_id)
        run = get_run(run_id)
        members = run.get("team_snapshot", {}).get("agents", [])
        agent = next((member for member in members if member["id"] == agent_id), None)
        if not agent:
            raise HTTPException(404, "本次团队没有此 Agent")
        agent = describe_agent(agent)
        extra_steps = {"ExpertOffer":"模型独立提案","OfferAssessment":"模型比较方案","OfferVote":"独立表决",
                       "ShelterProposal":"按任务约束试排","DesignReview":"模型复核验收条件"}
        for task in run["plan"].get("tasks", []):
            if task["agent_id"] != agent_id or task["output_schema"] not in extra_steps:
                continue
            agent["work_steps"].append({
                "name": task["name"], "task_id": task["task_id"],
                "execution": extra_steps[task["output_schema"]],
                "output": task["output_schema"] + "-" + task["task_id"],
            })
    else:
        agent = describe_agent(agent_definition(agent_id))
    return AgentCard.model_validate({
        "protocolVersion":"0.3.0","name":agent["name"],"description":f"{agent['name']}的研发协作能力",
        "url":f"{settings.A2A_BASE_URL}/a2a/{agent_id}","preferredTransport":"JSONRPC",
        "version":str(agent["version"]),"capabilities":{"streaming":False,"pushNotifications":False},
        "defaultInputModes":["text/plain"],"defaultOutputModes":["application/json"],
        "skills":[{
            "id":step["output"], "name":step["name"],
            "description":f"{step['execution']}，交付 {step['output']}", "tags":[step["task_id"]],
        } for step in agent["work_steps"]],
    }).model_dump(mode="json",by_alias=True,exclude_none=True)


def a2a_task(run_id,task_id,state):
    run_status = store.run_status(run_id)
    task_status = "canceled" if state["status"] == "cancelled" else state["status"]
    if run_status == "waiting_decision" and task_status not in {"completed","failed","canceled"}:
        task_status = "input-required"
    value = {
        "kind":"task","id":f"{run_id}:{task_id}:{state['attempt']}","contextId":run_id,
        "status":{"state":task_status},
        "metadata":{"runStatus":run_status,"executionState":"paused" if run_status == "paused" else "active"},
    }
    if "artifact_ref" in state:
        value["artifacts"] = [{
            "artifactId":str(uuid.uuid5(uuid.NAMESPACE_URL,value["id"])),
            "name":"task_output","parts":[{"kind":"data","data":state["artifact_ref"]}],
        }]
    return Task.model_validate(value).model_dump(mode="json",by_alias=True,exclude_none=True)


@app.post("/a2a/{agent_id}")
async def a2a_rpc(agent_id: str,body: dict,request: Request):
    method = body.get("method")
    req_id = body.get("id")
    params = body.get("params",{})
    if method == "tasks/cancel":
        if not secrets.compare_digest(request.headers.get("X-Agent-Dispatch",""),DISPATCH_TOKEN):
            return std_error(req_id,-32602,"This Agent accepts cancellation from the coordinator")
        try:
            task_key = CancelTaskRequest.model_validate(body).params.id
            run_id, task_id, attempt = task_key.split(":")
            run,task = runtime.task(run_id,agent_id,task_id)
            metadata = params.get("metadata") or {}
            state = runtime.cancel_task(run_id,task_id,int(attempt),agent_id,
                                        operator=str(metadata.get("operator") or "remote-coordinator")[:64],
                                        reason=str(metadata.get("reason") or ""))
            return std_result(req_id,a2a_task(run_id,task["task_id"],state))
        except (KeyError,TypeError,AttributeError):
            return std_error(req_id,-32001,"Task not found")
        except ValueError:
            return std_error(req_id,-32002,"Task not cancelable")
    if method == "tasks/get":
        try:
            task_key = GetTaskRequest.model_validate(body).params.id
            run_id, task_id, attempt = task_key.split(":")
            _,task = runtime.task(run_id,agent_id,task_id)
            state = store.task_state(run_id,task_id)
            if state and str(state["attempt"]) == attempt and state["status"] != "invalidated":
                return std_result(req_id,a2a_task(run_id,task["task_id"],state))
        except (KeyError,TypeError,ValueError,AttributeError):
            pass
        return std_error(req_id,-32001,"Task not found")
    if method != "message/send":
        return std_error(req_id,-32601,"Method not found")
    if not secrets.compare_digest(request.headers.get("X-Agent-Dispatch",""),DISPATCH_TOKEN):
        return std_error(req_id,-32602,"This Agent accepts tasks assigned by the coordinator")
    try:
        message = SendMessageRequest.model_validate(body).params.message.model_dump(mode="json",by_alias=True,exclude_none=True)
        metadata = message["metadata"]
        run_id,task_id,attempt = metadata["runId"],metadata["taskId"],metadata["attempt"]
        if settings.WORKER_MODE == "worker":
            await materialize_remote_run(runtime,run_id)
        run,task = runtime.task(run_id,agent_id,task_id)
        if run["status"] != "running" or not isinstance(attempt,int) or attempt <= 0:
            raise ValueError
        state,created = runtime.submission(run_id,task,attempt,message["messageId"])
    except (KeyError,TypeError,ValueError):
        return std_error(req_id,-32602,"Invalid task assignment")
    if created:
        schedule(runtime.tracked_worker(run_id,task,attempt,message["messageId"]))
    return std_result(req_id,a2a_task(run_id,task_id,state))


@app.post("/mcp")
async def mcp(body: dict,request: Request):
    method = body.get("method")
    req_id = body.get("id")
    params = body.get("params",{})
    if method == "initialize":
        return std_result(req_id,{"protocolVersion":PROTO_VERSION,"capabilities":{"tools":{}},"serverInfo":{"name":"engineering-tools","version":"2.0"}})
    if method == "notifications/initialized":
        return Response(status_code=202)
    if method == "ping":
        return std_result(req_id,{})
    if method == "tools/list":
        return std_result(req_id,{"tools":tool_cards()})
    if method != "tools/call":
        return std_error(req_id,-32601,"Method not found")
    if not secrets.compare_digest(request.headers.get("X-Agent-Dispatch",""),DISPATCH_TOKEN):
        return std_result(req_id,{"isError":True,"content":[{"type":"text","text":"工具调用需要已编排的任务"}]})
    try:
        args = params["arguments"]
        result = await tools.execute(args["run_id"],args["task_id"],args["agent_id"],params["name"],args["tool_arguments"])
        return std_result(req_id,{"content":[{"type":"text","text":json.dumps(result,ensure_ascii=False)}]})
    except (KeyError,ValueError,PermissionError,RuntimeError,httpx.HTTPError) as exc:
        return std_result(req_id,{"isError":True,"content":[{"type":"text","text":str(exc)[:300]}]})


@app.get("/mcp")
async def mcp_get():
    return Response(status_code=405,headers={"Allow":"POST"})
