"""Call the fixed publication's function through the ontology MCP server."""
import hashlib
import json
import re
import time
import uuid

import httpx

from . import settings
from .delivery_protocol import MCPConnection


class FunctionUnavailable(RuntimeError):
    """A failed check must not be presented as a business rule violation."""


def publication_evidence(config, prepared):
    """Pin only the executable publication, never draft trials or the rest of the catalogue."""
    record = prepared.get("function_definition")
    if record is None:
        return {}
    bound = config["validation"]["function"]
    if (not isinstance(record, dict) or record.get("origin") != "user" or record.get("status") != "published"
            or record.get("scene_id") != config["scene_id"] or record.get("capability") != config["scene_kind"]
            or any(record.get(k) != bound[k] for k in ("code", "revision"))
            or not isinstance(record.get("content"), str)
            or hashlib.sha256(record["content"].encode()).hexdigest() != record.get("source_sha256")):
        raise ValueError("本体返回的函数定义与场景绑定或源码摘要不符")
    fields = {"code", "revision", "scene_id", "version", "base_function", "source_sha256", "name",
              "description", "status", "content", "capability", "origin", "input_fields", "mandatory",
              "dependencies", "params"}
    return {"function_definition": {k: v for k, v in record.items() if k in fields}}


def validation_binding(delivery):
    explicit = delivery.get("validation")
    legacy = (delivery.get("discussion") or {}).get("function")
    bound = (explicit or {}).get("function")
    if explicit is not None and not bound:
        raise ValueError("强制核验缺少已发布的函数版本")
    if bound and legacy and bound != legacy:
        raise ValueError("协商函数与强制核验函数版本不一致")
    ref = bound or legacy
    if ref and not (ref.get("code") and ref.get("revision")):
        raise ValueError("本体函数必须指定编码和版本")
    return {"function": ref} if ref else None


def data_digest(snapshot):
    # Metric outputs and verified decisions are added while the run is executing.
    fields = ("scene", "objects", "links", "models", "sources", "metrics")
    data = {k: snapshot.get(k) for k in fields}
    return hashlib.sha256(json.dumps(data, sort_keys=True, allow_nan=False).encode()).hexdigest()


def checked_contract(output):
    if output.get("violation"):
        raise ValueError(output["violation"])
    contract = output["result"]
    if not isinstance(contract.get("facts"), dict) or not contract.get("instructions"):
        raise ValueError("本体函数未返回核验事实或提案要求")
    key = contract.get("snapshot_key")
    if key is not None and not re.fullmatch(r"[a-z][a-z0-9_]{0,60}_decision", str(key)):
        raise ValueError("本体函数使用了不安全的快照字段")
    return contract


def proposal_content(offer):
    return {k: offer[k] for k in ("title", "objective", "rationale", "risk", "assignments") if k in offer}


def function_display(definition, inputs, objects):
    """Expose only the public controls and their values to the standalone application."""
    names = {obj["id"]: obj.get("name") or obj["id"] for obj in objects}
    fields = []
    for field in definition.get("input_fields", []):
        key = field["code"]
        if field.get("hidden") or key not in inputs:
            continue
        value = inputs[key]
        if field["type"] == "object_list":
            value = "、".join(names.get(item, item) for item in value) or "无"
        elif field["type"] == "object":
            value = names.get(value, value)
        fields.append({"code": key, "label": field.get("label") or key, "value": value})
    return {"name": definition["name"], "version": definition["version"], "inputs": fields}


def verified_delivery(config, offer):
    network = config.get("function_contract", {}).get("network")
    return {"function": config["validation"]["function"], "inputs": config["function_inputs"],
            "scene_revision": config["scene_revision"], "candidate": offer,
            **({"network": network} if network else {}),
            **({"custom": config["function_display"]} if "function_display" in config else {})}


async def invoke(config, operation, proposal=None, *, plans=None, store=None, run_id=None, task_id="prepare"):
    arguments = {**config.get("function_inputs", {}), "operation": operation}
    if proposal is not None:
        arguments["proposal"] = proposal
    if plans is not None:
        arguments["plans"] = plans
    request = {"scene_id": config["scene_id"], "revision": config["scene_revision"], "arguments": arguments}
    expected = (config.get("validation") or config.get("discussion") or {}).get("function")
    if not expected or not expected.get("revision"):
        raise FunctionUnavailable("任务缺少固定函数版本，请绑定版本并重新发起")
    correlation = {"task_id": task_id, "tool": "ontology_run_function", "call_id": uuid.uuid4().hex}
    event = {**correlation, "arguments": request, "function": expected}
    started = time.monotonic()
    if store:
        store.event(run_id, "mcp_call", "platform", event)
    try:
        async with httpx.AsyncClient(base_url=settings.ONTOLOGY_BASE, timeout=15, trust_env=False) as client:
            rpc = MCPConnection(client, "/mcp", {"X-Agent-Role":"public"})
            if "ontology_run_function" not in await rpc.discover():
                raise RuntimeError("本体服务未发布函数工具")
            output = await rpc.call("ontology_run_function", request)
        if output.get("function") != expected:
            raise FunctionUnavailable("函数版本与当前场景绑定不一致")
        if not isinstance(output.get("result"), dict) and not output.get("violation"):
            raise FunctionUnavailable("本体函数没有返回核验结果")
    except (RuntimeError, ValueError, httpx.HTTPError, KeyError, AttributeError, TypeError) as exc:
        error = str(exc) if isinstance(exc, FunctionUnavailable) else (
            "本体函数调用超时，请稍后重试" if isinstance(exc, httpx.TimeoutException)
            else "本体函数调用失败，请检查服务、场景版本及函数绑定")
        if store:
            store.event(run_id, "mcp_result", "platform", {**correlation, "ok": False, "error": error,
                        "duration_ms": round(1000 * (time.monotonic() - started))})
        raise FunctionUnavailable(error) from exc
    if store:
        store.event(run_id, "mcp_result", "platform", {**correlation, "ok": True, "result": output,
                    "duration_ms": round(1000 * (time.monotonic() - started))})
    return output
