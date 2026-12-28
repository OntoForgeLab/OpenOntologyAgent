import json
import os
import secrets
import sys
import time
import uuid
from pathlib import Path
from shutil import copyfile

import httpx

from . import settings
from .delivery_contract import TOOLS
from .toolbox import source_hash

PROTO_VERSION = "2025-06-18"
AGENT_TARGET = os.getenv("AGENT_INTERNAL_URL", settings.A2A_BASE_URL)
# Standalone development keeps a random in-process token. Multi-process and
# dual-host deployments must inject the same secret on both sides.
DISPATCH_TOKEN = os.getenv("AGENT_DISPATCH_TOKEN") or secrets.token_urlsafe(32)
AUTH_USER = os.getenv("DEMO_USERNAME")
AUTH_PASSWORD = os.getenv("DEMO_PASSWORD")

INPUT_TOOL = {"ontology_get_snapshot", "ontology_query_objects", "ontology_get_related", "ontology_query_metrics"}
CODE_PATHS = {"src/index.html", "src/styles.css", "src/app.js", "tests/acceptance.json", "data/snapshot.json", "README.md"}
WRITABLE = {"repo_apply_patch": {"src/index.html", "src/styles.css", "src/app.js"}, "repo_apply_tests": {"tests/acceptance.json"}}
SOURCE_README = """# 业务应用与源码

## 直接打开应用

解压后，双击 [dist/index.html](dist/index.html)。页面已内嵌样式、JavaScript 和本次业务数据，用浏览器即可离线操作。

## 修改源码后重新构建

页面结构、样式和交互代码位于 `src/`，业务数据快照位于 `data/snapshot.json`，平台提供的组件位于 `app-baseline/`。

重新构建时需要 Python 3.12 和 Node.js 22.12 或以上版本。Python 将页面、样式、脚本和数据合成一个 HTML 文件，Node.js 检查 JavaScript 语法。

在解压目录运行以下命令，更新 `dist/index.html`。

```sh
python3 scripts/build_static.py .
```

## 可选的浏览器验收

安装 Playwright 和 Chromium 后，在解压目录运行以下命令。验收说明位于 `tests/`。

```sh
python3 scripts/test_static.py .
```
""".encode("utf-8")
REQUEST_FIELDS = {
    "ontology_query_objects": {"type", "q"},
    "ontology_get_related": {"object_id"},
    "ontology_query_metrics": {"metric_id", "group_object_id", "filters"},
    "ontology_get_snapshot": set(),
}


def local_auth():
    return (AUTH_USER, AUTH_PASSWORD) if AUTH_USER and AUTH_PASSWORD else None


def std_result(req_id, value):
    return {"jsonrpc":"2.0","id":req_id,"result":value}


def std_error(req_id, code, message):
    return {"jsonrpc":"2.0","id":req_id,"error":{"code":code,"message":message}}


def rpc_result(response):
    response.raise_for_status()
    data = response.json()
    if "error" in data:
        raise ValueError(data["error"].get("message", "protocol request failed"))
    return data["result"]


class MCPConnection:
    def __init__(self, client, endpoint, headers=None):
        self.client = client
        self.endpoint = endpoint
        self.headers = {"Accept":"application/json, text/event-stream", **(headers or {})}

    async def post(self, method, params=None, notify=False):
        request = {"jsonrpc":"2.0", "method":method}
        if not notify:
            request["id"] = uuid.uuid4().hex
        if params is not None:
            request["params"] = params
        response = await self.client.post(self.endpoint, headers=self.headers, json=request)
        if notify:
            response.raise_for_status()
            return None
        if session_id := response.headers.get("mcp-session-id"):
            self.headers["Mcp-Session-Id"] = session_id
        return rpc_result(response)

    async def discover(self):
        init = await self.post("initialize", {
            "protocolVersion": PROTO_VERSION, "capabilities": {},
            "clientInfo": {"name":"ontology-delivery-agent","version":"1.0"},
        })
        self.headers["MCP-Protocol-Version"] = init["protocolVersion"]
        await self.post("notifications/initialized", notify=True)
        return {tool["name"] for tool in (await self.post("tools/list"))["tools"]}

    async def call(self, name, args):
        result = await self.post("tools/call", {"name":name,"arguments":args})
        if result.get("isError"):
            raise RuntimeError(result["content"][0].get("text", "tool execution failed"))
        return json.loads(result["content"][0]["text"])


class PublicTools:
    def __init__(self, store):
        self.store = store

    async def call(self, run_id, task_id, role, name, args):
        async with httpx.AsyncClient(base_url=AGENT_TARGET,timeout=190,auth=local_auth(),trust_env=False) as client:
            endpoint = MCPConnection(client, "/mcp", {"X-Agent-Dispatch": DISPATCH_TOKEN})
            if name not in await endpoint.discover():
                raise RuntimeError(f"tool {name} is not registered")
            return await endpoint.call(name, {
                "run_id":run_id, "task_id":task_id, "agent_id":role, "tool_arguments":args,
            })

    async def execute(self, run_id, task_id, role, name, args):
        config = self.store.record("run_config", run_id)
        if not config:
            raise KeyError("unknown run")
        agent = next((a for a in config["team_snapshot"]["agents"] if a["id"] == role), None)
        run = self.store.get_run(run_id)
        task = next((t for t in run["plan"].get("tasks",[]) if t["task_id"] == task_id), None)
        if not task or not agent or role != task["agent_id"] or name not in agent["tools"]:
            raise PermissionError("tool not declared for this run and agent")
        event = {"task_id":task_id,"tool":name,"call_id":uuid.uuid4().hex}
        started = time.monotonic()
        self.store.event(run_id,"mcp_call",role,{**event,"arguments":{k:(sorted(v) if k == "files" else v) for k,v in args.items()}})
        try:
            outcome = await self.dispatch(run_id, config, name, args)
        except Exception as exc:
            self.store.event(run_id,"mcp_result",role,{**event,"ok":False,"error":type(exc).__name__,
                                                      "duration_ms": round((time.monotonic()-started)*1000)})
            raise
        public = summarize_tool(name,outcome)
        self.store.event(run_id,"mcp_result",role,{**event,"ok":True,"result":public,
                                                  "duration_ms":round((time.monotonic()-started)*1000)})
        return outcome

    async def dispatch(self, run_id, config, name, args):
        workspace = settings.RUNS / run_id / "workspace"
        if name in INPUT_TOOL:
            query = {key:value for key,value in args.items() if key in REQUEST_FIELDS[name]}
            query.update(scene_id=config["scene_id"],revision=config["scene_revision"])
            async with httpx.AsyncClient(base_url=settings.ONTOLOGY_BASE,timeout=90,trust_env=False) as client:
                endpoint = MCPConnection(client,"/mcp",{"X-Agent-Role":"public"})
                if name not in await endpoint.discover():
                    raise ValueError(f"本体 MCP 未提供 {name}")
                return await endpoint.call(name,query)
        if name == "docs_search":
            data = json.loads((workspace / "data/snapshot.json").read_text())
            rows = data.get("sources", [])
            if not rows:
                rows = [obj for obj in data.get("objects",[]) if obj.get("type") == "source-document"]
            return {"query": args.get("query",""), "sources": rows}
        if name == "repo_read":
            path = str(args["path"])
            if path not in CODE_PATHS:
                raise ValueError("file is not in the static source contract")
            return {"path":path,"text":(workspace / path).read_text(encoding="utf-8")}
        if name in WRITABLE:
            files = args["files"]
            if not files or not set(files) <= WRITABLE[name]:
                raise ValueError("file set does not match tool contract")
            for path, content in files.items():
                if not isinstance(content,str) or not (0 < len(content) < 100_000):
                    raise ValueError(f"invalid file: {path}")
            for path, content in files.items():
                (workspace / path).write_text(content,encoding="utf-8")
            return {"files":sorted(files),"source_revision":source_hash(workspace)}
        if name == "tests_run":
            return await trusted_script("test_static.py",workspace)
        if name == "build_preview":
            report = await trusted_script("build_static.py",workspace)
            if report["ok"]:
                report.update(source_revision=source_hash(workspace),demo_url=f"/api/agent/runs/{run_id}/demo")
            return report
        raise ValueError("unknown tool")


def summarize_tool(name,result):
    if name == "ontology_get_snapshot":
        return {"scene":result.get("scene",{}), "objects":len(result.get("objects",[])),
                "links":len(result.get("links",[])), "metrics":[m.get("id") for m in result.get("metrics",[])]}
    if name == "repo_read":
        return {"path":result["path"],"characters":len(result["text"])}
    if name == "ontology_query_objects":
        rows = result.get("objects",[]) if isinstance(result,dict) else result
        return {"count":len(rows),"object_refs":[r.get("id") for r in rows if isinstance(r,dict)]}
    return result


async def trusted_script(script,workspace):
    import asyncio
    env = {key:os.environ[key] for key in (
        "PATH", "TMPDIR", "TMP", "TEMP", "SYSTEMROOT", "HOME", "LANG", "NODE_PATH", "CI",
        "PLAYWRIGHT_BROWSERS_PATH", "PLAYWRIGHT_CHROMIUM_EXECUTABLE",
    ) if key in os.environ}
    child = await asyncio.create_subprocess_exec(
        sys.executable, "-X", "utf8", str(settings.ROOT / "scripts" / script), str(workspace),
        stdout=asyncio.subprocess.PIPE,stderr=asyncio.subprocess.PIPE,env=env,
    )
    try:
        stdout,stderr = await asyncio.wait_for(child.communicate(),timeout=165)
    except asyncio.TimeoutError:
        child.kill()
        await child.communicate()
        return {"ok":False,"error":f"{script} timed out"}
    output = stdout.decode(errors="replace").strip()
    report = {"stdout":output[-5000:]}
    try:
        raw = json.loads(output)
        if isinstance(raw,dict):
            report = raw
    except ValueError:
        pass
    if child.returncode and stderr:
        report["stderr"] = stderr.decode(errors="replace")[-3500:]
    report["ok"] = child.returncode == 0 and report.get("ok",True)
    return report


def prepare_workspace(path: Path, snapshot: dict):
    for directory in ("src", "data", "tests"):
        (path/directory).mkdir(parents=True,exist_ok=True)
    for path_name in ("index.html","styles.css"):
        source = settings.BASELINE / "static" / "src" / path_name
        target = path / "src" / path_name
        if not target.exists():
            copyfile(source,target)
    package_template = path / "app-baseline/static/src"
    package_template.mkdir(parents=True,exist_ok=True)
    trusted_scripts = path / "scripts"
    trusted_scripts.mkdir(parents=True,exist_ok=True)
    for name in ("index.html","evidence-workspace.css","evidence-workspace.js",
                 "operations.js","dispatch-board.js","industry-board.js","operations.css"):
        copyfile(settings.BASELINE / "static/src" / name,package_template / name)
    for script in ("build_static.py","test_static.py"):
        copyfile(settings.ROOT / "scripts" / script,trusted_scripts / script)
    if not (path / "data/snapshot.json").exists():
        (path / "data/snapshot.json").write_text(json.dumps(snapshot,ensure_ascii=False,indent=2),"utf-8")
    if not (path / "README.md").exists():
        (path / "README.md").write_bytes(SOURCE_README)


def tool_cards():
    schema = {
        "type":"object",
        "required":["run_id","task_id","agent_id","tool_arguments"],
        "properties":{
            "run_id":{"type":"string"},"task_id":{"type":"string"},
            "agent_id":{"type":"string"},"tool_arguments":{"type":"object"},
        },
    }
    return [{"name":name,"description":description,"inputSchema":schema} for name,description in TOOLS.items()]
