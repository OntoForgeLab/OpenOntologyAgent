"""Exercise the actual Agent HTTP routes, scheduler, storage and tool handlers in process.

ASGI replaces network transport. The selected discovery and source checks use no model.
"""
import asyncio
from io import BytesIO
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock
from zipfile import ZipFile

import httpx
import pytest

from app import delivery_protocol as protocol, settings
from app.delivery_contract import Registry
from app.delivery_runtime import DeliveryRuntime
from app.model_profiles import ModelProfiles
from app.ontology_functions import FunctionUnavailable, invoke
from app.store import Store
from app.toolbox import source_hash


@pytest.fixture
def workbench(tmp_path, monkeypatch):
    # Import after conftest has pointed RUNS and WORKBENCH_DB at isolated storage.
    from app import main

    store = Store(tmp_path / "protocol.db")
    registry = Registry(store)
    registry.seed()
    agents = registry.members(store.record("team", "team-shelter-allocation")["agent_ids"])
    tools = protocol.PublicTools(store)
    runtime = DeliveryRuntime(store, registry, tools)
    profiles = ModelProfiles(store)
    for key, obj in (("store", store), ("runtime", runtime), ("registry", registry),
                     ("tools", tools), ("model_profiles", profiles)):
        monkeypatch.setattr(main, key, obj)
    monkeypatch.setattr(settings, "MODEL_API_KEY", "")
    monkeypatch.setattr(settings, "MODEL_BASE_URL", "https://example.invalid/v1")
    for module in (main, protocol):
        monkeypatch.setattr(module, "AUTH_USER", "reader")
        monkeypatch.setattr(module, "AUTH_PASSWORD", "test-session")
    client = httpx.AsyncClient

    def local(**params):
        assert params["base_url"] == protocol.AGENT_TARGET
        return client(transport=httpx.ASGITransport(app=main.app), **params)

    monkeypatch.setattr(httpx, "AsyncClient", local)
    config = {"team_snapshot":{"agents":agents}, "scene_revision":"pinned", "scene_id":"training",
              "scene_kind":"shelter-allocation", "scene_name":"演练数据"}
    rid = store.create_run("training", "核对本次来源", "human", config)
    plan = runtime.plan(config["scene_kind"], "核对本次来源", agents)
    store.update_run(rid, plan=plan, status="running")
    path = settings.RUNS / rid / "workspace"
    protocol.prepare_workspace(path, {"sources":[{"id":"s1", "name":"本次公告"}]})
    return SimpleNamespace(main=main, store=store, rid=rid, path=path, config=config,
                           plan={t["task_id"]:t for t in plan["tasks"]}, runtime=runtime, tools=tools,
                           url="/api/agent/runs/" + rid, headers={"X-Agent-Dispatch":protocol.DISPATCH_TOKEN})


def session():
    return httpx.AsyncClient(base_url=protocol.AGENT_TARGET, auth=protocol.local_auth(), trust_env=False)


@pytest.mark.parametrize("mode", ["checked", "violation", "timeout", "mismatch", "missing", "unpublished"])
def test_ontology_function_pins_versions_and_distinguishes_business_results(tmp_path, monkeypatch, mode):
    store = Store(tmp_path / "functions.db")
    rid = store.create_run("demo", "复核已发布的函数版本", "human")
    fn = {"code":"capacity", "revision":"pinned"}
    config = {"scene_id":"demo", "scene_revision":"frozen", "validation":{"function":fn},
              "function_inputs":{"limit":7}, "operator_note":"internal-only"}
    seen = []

    def handle(request):
        assert request.headers["X-Agent-Role"] == "public" and request.url.path == "/mcp"
        rpc = json.loads(request.content)
        method = rpc["method"]
        seen.append(method)
        if method == "notifications/initialized":
            return httpx.Response(202)
        if method == "initialize":
            result = {"protocolVersion":protocol.PROTO_VERSION}
        elif method == "tools/list":
            result = {"tools":[] if mode == "unpublished" else [{"name":"ontology_run_function"}]}
        else:
            assert method == "tools/call" and rpc["params"]["name"] == "ontology_run_function"
            assert rpc["params"]["arguments"] == {"scene_id":"demo", "revision":"frozen",
                "arguments":{"operation":"validate", "limit":7, "proposal":{"who":"A"}, "plans":{"p":[]}}}
            if mode == "timeout":
                raise httpx.ReadTimeout("internal-only")
            value = {"function":fn}
            if mode == "mismatch":
                value["function"] = {**fn, "revision":"other"}
            if mode == "violation":
                value["violation"] = "超过上限"
            elif mode != "missing":
                value["result"] = {"served":5}
            result = {"content":[{"type":"text", "text":json.dumps(value)}]}
        return httpx.Response(200, json=protocol.std_result(rpc["id"], result))

    client = httpx.AsyncClient
    monkeypatch.setattr(httpx, "AsyncClient", lambda **kw:client(transport=httpx.MockTransport(handle), **kw))
    with pytest.raises(FunctionUnavailable, match="固定函数版本"):
        asyncio.run(invoke({**config, "validation":{}}, "validate"))
    assert not seen
    request = invoke(config, "validate", {"who":"A"}, plans={"p":[]}, store=store, run_id=rid)
    if mode in {"checked","violation"}:
        result = asyncio.run(request)
        if mode == "violation":
            assert result["violation"] == "超过上限"
        else:
            assert result["result"]["served"] == 5
    else:
        with pytest.raises(FunctionUnavailable):
            asyncio.run(request)
    assert seen[:3] == ["initialize", "notifications/initialized", "tools/list"]
    assert seen.count("tools/call") == (mode != "unpublished")
    sent, received = store.events(rid)[-2:]
    assert sent["payload"]["function"] == fn
    assert sent["payload"]["call_id"] == received["payload"]["call_id"]
    assert received["payload"]["ok"] == (mode in {"checked","violation"})
    assert "internal-only" not in str(store.events(rid))


def test_coordinator_to_agent_to_mcp_and_artifact_reference(workbench):
    w = workbench
    task = w.plan["sources"]
    agent = task["agent_id"]

    async def exercise():
        async with session() as client:
            assert (await client.get(w.url, auth=None)).status_code == 401
            assert (await client.get("/api/agent/agents")).is_success
            assert (await client.get("/a2a/other/.well-known/agent-card.json", params={"run_id":w.rid})).status_code == 404
            await w.runtime.send(client, w.rid, task)
            state = w.store.task_state(w.rid, "sources")
            assert state["status"] == "completed" and not w.runtime.busy(w.rid)
            assert w.store.latest_artifact(w.rid, "sources")["content"] == {
                "query":"演练数据", "sources":[{"id":"s1", "name":"本次公告"}]}
            envelope = {"jsonrpc":"2.0", "id":"req", "method":"tasks/get",
                        "params":{"id":w.rid + ":sources:1"}}
            result = (await client.post("/a2a/" + agent, json=envelope)).json()["result"]
            assert result["status"]["state"] == "completed"
            assert result["artifacts"][0]["parts"][0]["data"] == {"artifact_id":"sources", "version":1}
            assert "本次公告" not in str(result)
            assert "error" in (await client.post("/a2a/developer", json=envelope)).json()
            # A repeated assignment must not execute a second tool call.
            message = {"messageId":state["message_id"], "kind":"message", "role":"user",
                       "parts":[{"kind":"text", "text":task["name"]}],
                       "metadata":{"runId":w.rid, "taskId":"sources", "attempt":1}}
            request = {**envelope, "method":"message/send", "params":{"message":message}}
            assert "error" in (await client.post("/a2a/"+agent, json=request)).json()
            replay = await client.post("/a2a/"+agent, json=request, headers=w.headers)
            assert replay.json()["result"] == result
            assert w.store.metrics(w.rid)["mcp_calls"] == 1
            assert w.store.metrics(w.rid)["a2a_messages"] == 2
            w.store.save_task_state(w.rid, "sources", attempt=1, status="invalidated")
            assert (await client.post("/a2a/"+agent, json=envelope)).json()["error"]["code"] == -32001

    asyncio.run(exercise())


def test_mcp_discovery_scoped_writes_and_public_replay(workbench):
    w = workbench

    async def exercise():
        async with session() as client:
            assert (await client.get("/mcp")).status_code == 405
            endpoint = protocol.MCPConnection(client, "/mcp")
            assert await endpoint.discover() == set(protocol.TOOLS)
            assert await endpoint.post("ping") == {}
            assert endpoint.headers["MCP-Protocol-Version"] == protocol.PROTO_VERSION
            with pytest.raises(RuntimeError, match="已编排"):
                await endpoint.call("repo_read", {})
            tool = w.tools.call
            args = {"files":{"src/app.js":"const note = '本次交互';"}}
            before = source_hash(w.path)
            for node, actor in (("quality", "tester"), ("implementation", "tester")):
                with pytest.raises(RuntimeError, match="not declared"):
                    await tool(w.rid, node, actor, "repo_apply_patch", args)
            assert w.store.metrics(w.rid)["mcp_calls"] == 0
            with pytest.raises(RuntimeError, match="file set"):
                await tool(w.rid, "implementation", "developer", "repo_apply_patch",
                           {"files":{"tests/acceptance.json":"{}"}})
            assert source_hash(w.path) == before
            written = await tool(w.rid, "implementation", "developer", "repo_apply_patch", args)
            assert written["source_revision"] == source_hash(w.path) != before
            read = await tool(w.rid, "implementation", "developer", "repo_read", {"path":"src/app.js"})
            assert read["text"] == args["files"]["src/app.js"]
            await tool(w.rid, "quality", "tester", "repo_apply_tests", {"files":{"tests/acceptance.json":"{}"}})
            w.store.artifact(w.rid, "private", {"note":"限内部使用"}, "tester", ["tester"])
            w.store.artifact(w.rid, "checked", {"note":"公开证据"}, "tester", ["public"])
            for path in ("", "/replay", "/replay/download"):
                result = await client.get(w.url+path)
                assert result.status_code == 200
                assert "公开证据" in result.text and "限内部使用" not in result.text
                assert "本次交互" not in result.text and protocol.DISPATCH_TOKEN not in result.text
            events = (await client.get(w.url+"/events")).json()
            calls = [e["payload"] for e in events if e["type"] == "mcp_call"]
            results = [e["payload"] for e in events if e["type"] == "mcp_result"]
            assert [e["call_id"] for e in calls] == [e["call_id"] for e in results]
            assert [e["ok"] for e in results] == [False, True, True, True]
            assert results[2]["result"] == {"path":"src/app.js", "characters":len(read["text"])}

    asyncio.run(exercise())


def test_pause_resume_retry_redo_and_version_gate(workbench, monkeypatch):
    w = workbench
    w.runtime.start = AsyncMock()

    async def exercise():
        async with session() as client:
            async def command(path, expected=200):
                response = await client.post(w.url+path)
                assert response.status_code == expected, response.text

            await command("/resume", 409)
            await command("/pause")
            await command("/pause", 409)
            assert w.store.run_status(w.rid) == "paused"
            key = (w.rid, "sources", 1, "waiting")
            w.runtime.in_flight.add(key)
            await command("/resume", 409)
            await command("/tasks/sources/redo", 422)
            w.runtime.in_flight.discard(key)
            w.store.artifact(w.rid, "AgentManifest", {"runtime_sha256":"version-a"}, "platform", ["public"])
            monkeypatch.setenv("WORKBENCH_RUNTIME_SHA256", "version-b")
            await command("/resume", 409)
            assert not w.runtime.start.called
            monkeypatch.setenv("WORKBENCH_RUNTIME_SHA256", "version-a")
            await command("/resume")
            assert w.store.run_status(w.rid) == "queued"
            await command("/retry", 409)
            w.store.update_run(w.rid, status="failed", error="暂时失败")
            await command("/retry")
            assert w.store.get_run(w.rid)["error"] is None
            for node in w.plan:
                w.store.save_task_state(w.rid, node, attempt=1, status="completed")
            w.store.update_run(w.rid, status="completed", demo_url="/example")
            await command("/tasks/sources/redo?operator=automated-test")
            assert w.store.get_run(w.rid)["demo_url"] is None
            states = {row["task_id"]:row["status"] for row in w.store.task_states(w.rid)}
            assert {k for k,v in states.items() if v == "invalidated"} == {"sources","design","shell","implementation","quality"}
            assert states["metrics"] == "completed"
            assert w.runtime.start.await_count == 3
            assert w.store.metrics(w.rid)["human_interventions"] == 2

    asyncio.run(exercise())


@pytest.mark.parametrize("old_readme", [None, b"# Old source instructions\n"])
def test_download_gates_and_restart_leave_interrupted_work_paused(workbench, old_readme):
    w = workbench
    readme = w.path / "README.md"
    if old_readme:
        readme.write_bytes(old_readme)
    revision = source_hash(w.path)

    async def exercise():
        async with w.main.lifespan(w.main.app), session() as client:
            assert w.store.run_status(w.rid) == "paused"
            assert w.store.events(w.rid)[-1]["type"] == "run_interrupted"
            assert (await client.get("/health", auth=None)).is_success
            assert (await client.get(w.url+"/source/download")).status_code == 404
            assert (await client.get(w.url+"/demo")).status_code == 404
            assert (await client.post(w.url+"/demo/start")).status_code == 409
            dist = w.path / "dist"
            dist.mkdir()
            (dist / "index.html").write_text("<p>验收示例</p>")
            (dist / "debug.js").write_text("void 0;")
            w.store.update_run(w.rid,status="completed",demo_url="/demo/"+w.rid+"/")
            assert (await client.post(w.url+"/demo/start")).json()["demo_url"] == "/demo/"+w.rid+"/"
            preview = await client.get(w.url+"/demo")
            assert "验收示例" in preview.text and "connect-src 'none'" in preview.headers["content-security-policy"]
            archive = await client.get(w.url+"/source/download")
            with ZipFile(BytesIO(archive.content)) as source:
                assert source.read("dist/index.html") == preview.content
                assert "dist/debug.js" not in source.namelist()
                assert source.read("README.md") == protocol.SOURCE_README
                if old_readme:
                    assert source.read("evidence/source-README.md") == old_readme
                else:
                    assert "evidence/source-README.md" not in source.namelist()
                assert json.loads(source.read("data/snapshot.json"))["sources"][0]["id"] == "s1"
            assert source_hash(w.path) == revision

    asyncio.run(exercise())


def test_a2a_cancel_is_authenticated_idempotent_and_terminal(workbench):
    w = workbench
    task = w.plan["sources"]
    agent = task["agent_id"]
    w.store.save_task_state(w.rid,"sources",attempt=1,status="submitted",message_id="cancel-me")
    envelope = {"jsonrpc":"2.0","id":"cancel","method":"tasks/cancel",
                "params":{"id":w.rid+":sources:1","metadata":{"operator":"local-user","reason":"评审取消"}}}

    async def exercise():
        async with session() as client:
            denied = await client.post("/a2a/"+agent,json=envelope)
            assert denied.json()["error"]["code"] == -32602
            response = await client.post("/a2a/"+agent,json=envelope,headers=w.headers)
            result = response.json()["result"]
            assert result["status"]["state"] == "canceled"
            assert result["metadata"]["runStatus"] == "running"
            repeated = await client.post("/a2a/"+agent,json=envelope,headers=w.headers)
            assert repeated.json()["result"]["status"]["state"] == "canceled"
            events = w.store.events(w.rid)
            assert sum(e["type"] == "task_cancelled" for e in events) == 1
            assert next(e for e in events if e["type"] == "task_cancelled")["actor"] == "local-user"
            w.store.save_task_state(w.rid,"sources",attempt=1,status="completed",message_id="cancel-me")
            terminal = await client.post("/a2a/"+agent,json=envelope,headers=w.headers)
            assert terminal.json()["error"]["code"] == -32002

    asyncio.run(exercise())


def test_a2a_query_exposes_pause_and_decision_wait(workbench):
    w = workbench
    task = w.plan["sources"]
    agent = task["agent_id"]
    w.store.save_task_state(w.rid,"sources",attempt=1,status="working",message_id="pause-me")
    envelope = {"jsonrpc":"2.0","id":"get","method":"tasks/get","params":{"id":w.rid+":sources:1"}}

    async def exercise():
        async with session() as client:
            w.store.update_run(w.rid,status="paused")
            paused = (await client.post("/a2a/"+agent,json=envelope)).json()["result"]
            assert paused["status"]["state"] == "working"
            assert paused["metadata"] == {"runStatus":"paused","executionState":"paused"}
            w.store.update_run(w.rid,status="waiting_decision")
            waiting = (await client.post("/a2a/"+agent,json=envelope)).json()["result"]
            assert waiting["status"]["state"] == "input-required"
            assert waiting["metadata"]["runStatus"] == "waiting_decision"

    asyncio.run(exercise())


def test_cancel_run_stops_in_flight_worker_and_preserves_replay(workbench):
    w = workbench
    task = w.plan["sources"]
    agent = task["agent_id"]
    started = asyncio.Event()

    async def blocked(*_args):
        started.set()
        await asyncio.Event().wait()

    w.runtime.worker = blocked
    message = {"messageId":"in-flight-cancel","kind":"message","role":"user",
               "parts":[{"kind":"text","text":task["name"]}],
               "metadata":{"runId":w.rid,"taskId":"sources","attempt":1}}
    envelope = {"jsonrpc":"2.0","id":"send","method":"message/send","params":{"message":message}}

    async def exercise():
        async with session() as client:
            sent = await client.post("/a2a/"+agent,json=envelope,headers=w.headers)
            assert sent.json()["result"]["status"]["state"] == "submitted"
            await asyncio.wait_for(started.wait(),1)
            response = await client.post(w.url+"/cancel",params={"reason":"停止本次验收"})
            assert response.status_code == 200, response.text
            assert response.json()["status"] == "cancelled"
            for _ in range(20):
                if not w.runtime.busy(w.rid):
                    break
                await asyncio.sleep(0)
            assert not w.runtime.busy(w.rid)
            assert w.store.task_state(w.rid,"sources")["status"] == "cancelled"
            assert (await client.post(w.url+"/cancel")).status_code == 200
            assert (await client.post(w.url+"/pause")).status_code == 409
            assert (await client.post(w.url+"/resume")).status_code == 409
            assert (await client.post(w.url+"/retry")).status_code == 409
            events = w.store.events(w.rid)
            assert [e["type"] for e in events if e["type"] in {"task_cancelled","run_cancelled"}] == [
                "task_cancelled","run_cancelled"]
            assert not [e for e in events if e["type"] == "task_completed"]

    asyncio.run(exercise())
