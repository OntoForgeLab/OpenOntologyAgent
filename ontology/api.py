"""The workbench HTTP API and the ontology MCP endpoint share the same operations."""
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Annotated
from urllib.parse import urlsplit

from fastapi import APIRouter, Depends, FastAPI, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import ValidationError

from . import contracts, metrics
from .catalog import Catalog, connect
from .execution import interpret
from .publications import Problem, decode, encode, require

TOOLS = {
    "ontology_query_objects": ("查询指定版本的对象实例", [], ["type", "q"]),
    "ontology_get_related": ("沿本体关系查找明细", ["object_id"], []),
    "ontology_query_metrics": ("按已发布口径计算指标", ["metric_id"], ["group_object_id", "filters"]),
    "ontology_get_snapshot": ("读取场景、数据、关系及指标的发布快照", [], []),
    "ontology_run_function": ("按场景版本调用绑定的本体函数", ["revision", "arguments"], []),
    "ontology_apply_action": ("登记幂等资料核验结论", ["action", "command_id"], ["properties"]),
}


def tools():
    for name, (description, required, optional) in TOOLS.items():
        fields = ["scene_id", "revision", *required, *optional]
        props = {k: {"type": "object" if k in ("filters", "properties", "arguments") else "string"} for k in fields}
        yield dict(name=name, description=description,
                   inputSchema=dict(type="object", properties=props, required=["scene_id", *required]))


def call(store, name, args, role):
    sid, rev = args.get("scene_id"), args.get("revision", "")
    require(name in TOOLS and isinstance(sid, str) and sid and isinstance(rev, str), "请检查工具名、场景和版本")
    if name == "ontology_run_function":
        require(isinstance(args.get("arguments"), dict), "请提供函数参数")
        return store.functions.run(sid, rev, role, args.get("arguments") or {})
    if name == "ontology_apply_action":
        props = dict(args.get("properties") or {})
        if rev:
            props["revision"] = rev
        return store.review(sid, args.get("action"), args.get("command_id"), props, role)
    if name == "ontology_get_snapshot":
        return store.read(sid, rev, role)
    if name == "ontology_query_metrics":
        snap = store.snapshot(sid, rev, role)
        return metrics.query(snap, args.get("metric_id"), store.cube, args.get("group_object_id", ""), args.get("filters"))
    snap = store.snapshot(sid, rev, role) if rev or store.latest(sid) else {"objects": [], "links": []}
    if name == "ontology_query_objects":
        kind, search = args.get("type"), args.get("q", "").lower()
        return [o for o in snap["objects"] if (not kind or o["type"] == kind)
                and search in (o["name"] + " " + o["id"]).lower()]
    target = args.get("object_id")
    links = [l for l in snap["links"] if not target or target in (l["source"], l["target"])]
    neighbors = {l[k] for l in links for k in ("source", "target")}
    return dict(links=links, objects=[o for o in snap["objects"] if not target or o["id"] in neighbors])


def role(request: Request):
    return request.headers.get("X-Agent-Role") or "admin"


def session(request: Request):
    with connect(request.app.state.database, request.app.state.compiler) as db:
        yield db


Store = Annotated[Catalog, Depends(session)]
Role = Annotated[str, Depends(role)]
router = APIRouter(prefix="/api/ontology")


@router.get("/models")
def models(store: Store):
    return {"data": store.models()}


@router.get("/domain-templates")
def templates(store: Store):
    return {"data": store.templates()}


@router.get("/domain-templates/{id}/versions/{revision}")
def template(store: Store, id: str, revision: str):
    return {"data": store.describe(id, revision)}


@router.post("/domain-models/preview")
@router.post("/domain-models/import")
def import_model(store: Store, request: Request, body: dict):
    return {"data": store.import_model(body, request.url.path.endswith("/preview"))}


@router.post("/scene-packages/preview")
@router.post("/scene-packages/import")
def import_scene(store: Store, request: Request, body: dict, base_revision: str = ""):
    return {"data": store.import_package(body, base_revision, preview=request.url.path.endswith("/preview"))}


@router.get("/datasets")
def datasets(store: Store):
    return {"data": store.datasets()}


@router.get("/datasets/{id}")
def dataset(store: Store, id: str):
    return {"data": store.dataset(id, metadata=True)}


@router.get("/scenes")
def scenes(store: Store):
    return {"data": store.scenes()}


@router.post("/scenes", status_code=201)
def create(store: Store, body: dict):
    return {"data": store.save(body)}


@router.put("/scenes/{id}")
def update(store: Store, id: str, body: dict):
    return {"data": store.save(body, id)}


@router.get("/scenes/{id}")
def scene(store: Store, id: str):
    return {"data": store.scene(id)}


@router.get("/scenes/{id}/package")
def export(store: Store, id: str, caller: Role, revision: str = ""):
    snap = store.snapshot(id, revision, caller)
    require(snap["scene"].get("delivery"), "历史场景缺少可移植交付配置")
    return JSONResponse(dict(format_version=1, **snap), headers={"Content-Disposition": f'attachment; filename="{id}.json"'})


@router.post("/scenes/{id}/publish")
def publish(store: Store, id: str):
    return {"data": store.publish(id)}


@router.get("/scenes/{id}/snapshot")
def snapshot(store: Store, id: str, caller: Role, revision: str = "", for_run: bool = False):
    return {"data": store.read(id, revision, caller, for_run)}


@router.get("/scenes/{id}/reviews")
def reviews(store: Store, id: str, revision: str = ""):
    return {"data": store.reviews(id, revision)}


@router.post("/scenes/{id}/actions/{action}")
def action(store: Store, id: str, caller: Role, action: str, body: dict):
    return {"data": store.review(id, action, body.get("command_id"), body.get("properties") or {}, caller)}


@router.get("/objects")
def objects(store: Store, request: Request, caller: Role):
    return {"data": call(store, "ontology_query_objects", request.query_params, caller)}


@router.get("/related")
def related(store: Store, request: Request, caller: Role):
    return {"data": call(store, "ontology_get_related", request.query_params, caller)}


@router.get("/metrics")
def measures(store: Store, caller: Role, scene_id: str = "", revision: str = ""):
    return {"data": store.snapshot(scene_id, revision, caller)["metrics"] if revision or store.latest(scene_id) else []}


@router.post("/scenes/{id}/metrics/query")
def query(store: Store, id: str, caller: Role, body: dict, revision: str = ""):
    args = decode(contracts.Query, body)
    args.update(scene_id=id, revision=args["revision"] or revision)
    return {"data": call(store, "ontology_query_metrics", args, caller)}


@router.get("/functions")
def functions(store: Store):
    return {"data": store.functions.versions()}


@router.get("/functions/drafts")
def drafts(store: Store):
    return {"data": store.functions.drafts()}


@router.post("/functions/check")
def check(body: dict):
    require(set(body) == {"code", "content"} and all(isinstance(v, str) for v in body.values()), "无效函数请求")
    try:
        interpret(body)
    except Problem as e:
        raise Problem(str(e), 422) from e
    return {"data": {"valid": True}}


@router.put("/functions/{code}/draft")
def save_draft(store: Store, code: str, body: dict):
    return {"data": store.functions.save(code, decode(contracts.FunctionDraft, body))}


@router.post("/functions/{code}/trial")
def trial(store: Store, code: str, body: dict):
    return {"data": store.functions.trial(code, decode(contracts.FunctionTrialRequest, body))}


@router.post("/functions/{code}/publish")
def publish_function(store: Store, code: str, body: dict):
    require(set(body) == {"version"} and type(body["version"]) is int, "请指定版本")
    return {"data": store.functions.publish(code, body["version"])}


def error(message, status=400):
    data = {"error": message}
    if status == 422:
        data["message"] = message
    return JSONResponse(data, status_code=status)


def mcp(store: Store, caller: Role, body: dict):
    reply = dict(jsonrpc="2.0", id=body.get("id"))
    method = body.get("method")
    if method == "initialize":
        result = dict(protocolVersion="2025-06-18", capabilities={"tools": {}},
                      serverInfo={"name": "ontology", "version": "1.0.0"})
    elif method == "notifications/initialized":
        return Response(status_code=202)
    elif method == "tools/list":
        result = {"tools": list(tools())}
    elif method == "tools/call":
        params = body.get("params") or {}
        try:
            value = call(store, params.get("name"), params.get("arguments") or {}, caller)
            result = {"content": [{"type": "text", "text": encode(value)}]}
        except (ValueError, KeyError, AttributeError, TypeError) as exc:
            result = {"content": [{"type": "text", "text": str(exc) if isinstance(exc, Problem) else "工具参数无效"}],
                      "isError": True}
    else:
        return dict(reply, error={"code": -32602, "message": f"unsupported MCP method {method}"})
    return dict(reply, result=result)


def create_app(database, folder, compiler=None):
    @asynccontextmanager
    async def lifespan(_):
        Path(database).parent.mkdir(parents=True, exist_ok=True)
        with connect(database, compiler) as store:
            store.initialize(Path(folder))
        yield

    app = FastAPI(title="OpenOntologyAgent Ontology", lifespan=lifespan, docs_url=None, redoc_url=None)
    app.state.database, app.state.compiler = database, compiler
    app.include_router(router)
    app.post("/mcp")(mcp)

    @app.get("/health")
    def health():
        return {"data": {"status": "ok", "service": "ontology"}}

    @app.exception_handler(Problem)
    async def problem(_, exc):
        return error(str(exc), exc.status)

    @app.exception_handler(RequestValidationError)
    @app.exception_handler(ValidationError)
    @app.exception_handler(ValueError)
    async def invalid(_, exc):
        if isinstance(exc, ValidationError):
            issue = exc.errors()[0]
            return error("无效字段 " + ".".join(map(str, issue["loc"])))
        return error("输入格式或字段值无效")

    @app.middleware("http")
    async def headers(request, next_request):
        h = request.headers
        if request.method in ("PUT", "POST"):
            edit = request.url.path.startswith("/api/ontology/functions/")
            if edit:
                if h.get("content-type", "").split(";")[0].strip().lower() != "application/json":
                    return error("函数操作需要 application/json", 415)
                try:
                    origin = urlsplit(h["origin"]) if "origin" in h else None
                except ValueError:
                    return error("来源无效", 403)
                if h.get("sec-fetch-site", "").lower() == "cross-site" or (origin and
                        (origin.scheme not in ("http", "https") or origin.username is not None
                         or origin.netloc.lower() != h.get("host", "").lower())):
                    return error("请从工作台同源提交函数操作", 403)
            limit = 512 << 10 if edit else 32 << 20
            size = h.get("content-length", "0")
            if not size.isdecimal() or len(size) > 16 or int(size) > limit or len(await request.body()) > limit:
                return error("请求体超过限制")
        response = Response(status_code=204) if request.method == "OPTIONS" else await next_request(request)
        response.headers.update({"Access-Control-Allow-Origin": "*",
                                 "Access-Control-Allow-Headers": "Content-Type,X-Agent-Role,MCP-Protocol-Version,Accept",
                                 "Access-Control-Allow-Methods": "GET,POST,PUT,OPTIONS"})
        return response

    return app
