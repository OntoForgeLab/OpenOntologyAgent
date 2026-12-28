"""Pinned built-ins and isolated, interpreted business extensions."""
from hashlib import sha256
import json
import math
from pathlib import Path
import re
import subprocess
import sys
from threading import BoundedSemaphore

from .contracts import FunctionInput
from .publications import Problem, decode, digest, encode, index, require

ROOT = Path(__file__).parent
RUNNER = (ROOT / "function_runner.py").read_text()
SLOTS = BoundedSemaphore(6)
PARAMS = [
    dict(name=name, code=code, type="dict", inputType=mode, uiType="", idx=i)
    for i, (name, code, mode) in enumerate([
        ("已发布快照", "snapshot", "input"), ("调用参数", "arguments", "input"), ("核验结果", "result", "output")
    ], 1)
]
CONTROL = {"operation", "plans", "proposal"}
RESERVED = set("""id title objective rationale risk assignments producer proposer preferred reason conflict
summary input_fields facts instructions review_instructions base_function function revision validation
mapping compare snapshot_key delivery_fields validate_review result violation verified_delivery carry_forward
network mapping_choices assignment_ref verified waiting rows served decision constructor prototype __proto__""".split())


def ref(fn):
    return {"code": fn["code"], "revision": fn["revision"]} if fn else None


def revision(fn):
    return digest({k: v for k, v in fn.items() if k not in {"version", "status", "revision", "trials"}}, sort=True)


def load_builtins():
    folder = ROOT / "functions"
    result = {}
    for name, origin in (("registry", "registry"), ("versions", "archive")):
        for fn in json.loads((folder / (name + ".json")).read_bytes()):
            code = fn["code"]
            require(re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", code), "无效内置函数")
            content = fn.get("content") or (folder / (code + ".py")).read_text()
            key = sha256(content.encode()).hexdigest()
            require(fn.get("revision", key) == key and (code, key) not in result, "内置函数版本不一致")
            fn.update(origin=origin, content=content, revision=key, params=fn.get("params") or PARAMS)
            if fn.get("input_fields"):
                fn["input_fields"] = [decode(FunctionInput, v) for v in fn["input_fields"]]
            result[code, key] = fn
    return result


BUILTINS = load_builtins()
MANDATORY = {fn["capability"]: fn for fn in BUILTINS.values() if fn["origin"] == "registry" and fn.get("mandatory")}


def required_base(fn):
    binding = fn.get("base_function")
    expected = MANDATORY.get(fn["capability"])
    if not binding and not expected:
        return None
    base = binding and BUILTINS.get((binding["code"], binding["revision"]))
    require(base and expected and base["code"] == expected["code"] and base["capability"] == fn["capability"],
            "缺少兼容的内置必检版本")
    return base


def validate_dependencies(fn, snap):
    if fn["origin"] == "user":
        base = required_base(fn)
        if base:
            validate_dependencies(base, snap)
    deps = fn.get("dependencies", {})
    kinds = {t["id"]: {f["name"] for f in t["fields"]} for m in snap["models"] for t in m["objects"]}
    relations = {l["id"]: [l["source"], l["target"]] for m in snap["models"] for l in m["links"]}
    for typ, fields in deps.get("objects", {}).items():
        rows = [o for o in snap["objects"] if o["type"] == typ]
        require(rows, f"缺少 {typ} 类型的对象")
        for key in fields:
            require(key in kinds.get(typ, ()) and all((o["properties"] or {}).get(key) is not None for o in rows),
                    f"缺少必需字段 {typ}.{key}")
    for key, pair in deps.get("links", {}).items():
        require(relations.get(key) == pair, f"缺少关系或方向不匹配 {key}")
    for field in fn.get("input_fields", []):
        if field.get("object_type"):
            require(any(o["type"] == field["object_type"] for o in snap["objects"]), "缺少参数引用的对象类型")


def merge_fields(base, fields):
    output = index((base or {}).get("input_fields"), "code")
    for code, f in index(fields, "code").items():
        require(re.fullmatch(r"[A-Za-z][A-Za-z0-9_]{0,63}", code) and f["label"].strip()
                and len(f["label"]) <= 96, "任务参数编码无效或缺少名称")
        if code in output:
            require(f == output[code], f"不可改变内置参数 {code}")
            continue
        require(code not in CONTROL | {"snapshot", "function", "revision", "function_ref", "constructor", "prototype"}
                and not f.get("hidden"), "自定义参数不能隐藏或占用协议字段")
        require((f["type"] in ("object", "object_list") and f.get("object_type", "").strip())
                or (f["type"] in ("string", "integer", "number", "boolean") and not f.get("object_type")),
                f"请核对 {code} 的参数类型")
        output[code] = f
    require(len(output) <= 32, "任务参数不能超过 32 项")
    return list(output.values())


def check_inputs(fn, args):
    fields = index(fn.get("input_fields"), "code")
    for key, field in fields.items():
        require(not field["required"] or args.get(key) not in (None, ""), f"缺少任务参数 {field['label']}")
    for key in args.keys() - CONTROL:
        require(key in fields, f"函数未声明任务参数 {key}")
        field, v = fields[key], args[key]
        kind = field["type"]
        match kind:
            case "string" | "object":
                valid = isinstance(v, str) and (kind == "object" or len(v) <= 512)
            case "number" | "integer":
                valid = type(v) in (int, float) and math.isfinite(v)
                if kind == "integer":
                    valid = valid and v == int(v) and abs(v) < 2**53
            case "boolean":
                valid = isinstance(v, bool)
            case "object_list":
                valid = (isinstance(v, list) and len(v) <= 500 and (v or not field["required"])
                         and all(isinstance(k, str) and k for k in v))
            case "mapping":
                valid = isinstance(v, dict) and len(v) <= 500 and all(isinstance(i, str) for i in v.values())
            case _:
                valid = False
        require(valid, f"参数 {key} 需符合 {kind} 类型")


def execute(script, request, *, restricted):
    data = encode(request).encode()
    require(len(data) <= 8 << 20, "函数输入超过 8 MiB")
    require(SLOTS.acquire(timeout=5), "等待函数执行超时")
    try:
        output = subprocess.run([sys.executable, "-I", "-S", "-B", "-X", "utf8", "-c", script], input=data,
                                env={"LANG": "C"}, timeout=5 if restricted else 8, capture_output=True, check=True)
        require(not restricted or len(output.stdout) <= 256 << 10, "函数结果超过 256 KiB")
        response = json.loads(output.stdout)
    except (subprocess.SubprocessError, json.JSONDecodeError, OSError) as exc:
        raise Problem("函数执行失败或超时，请核对输入及计算量") from exc
    finally:
        SLOTS.release()
    require(not response.get("error"), response.get("error", ""))
    require(isinstance(response.get("result"), dict) or response.get("violation"), "函数结果无效")
    return {"result": response.get("result"), **({"violation": response["violation"]} if response.get("violation") else {})}


def interpret(fn, snap=None, args=None, base_args=None):
    # User text is always JSON input to the restricted interpreter.
    require(0 < len(fn["content"].encode()) <= 32768 and 0 < len(fn["code"]) <= 64, "请填写函数编码与源码，最长 32 KiB")
    payload = dict(code=fn["code"], source=fn["content"], snapshot=snap, arguments=args)
    script = RUNNER
    if base_args is not None:
        base = required_base(fn)
        script = base["content"] + "\n_compiled_base = " + base["code"] + "\n" + script
        payload["base_arguments"] = base_args
    return execute(script, payload, restricted=True)


def builtin(fn, snap, args):
    trusted = BUILTINS[fn["code"], fn["revision"]]
    script = trusted["content"] + "\nimport json, sys\ntry:\n    print(json.dumps(" + trusted["code"] + (
        "(*json.load(sys.stdin)),ensure_ascii=True))\nexcept ValueError as e:\n    print(json.dumps({'violation':str(e)}))")
    return execute(script, [snap, args], restricted=False)


def extend(target, extra, protected=()):
    for k in extra:
        require(k.strip() and k not in RESERVED and k not in target and k not in protected, f"扩展结果不得覆盖字段 {k}")
    target.update(extra)


def extension(fn, snap, args):
    require(fn["scene_id"] == snap["scene"]["id"] and fn["capability"] == snap["scene"]["kind"], "函数场景不匹配")
    base = required_base(fn)
    inherited = (base or {}).get("input_fields", [])
    objects = {o["id"]: o["type"] for o in snap["objects"]}
    for f in fn.get("input_fields", []):
        if f in inherited or not f.get("object_type") or f["code"] not in args:
            continue
        v = args[f["code"]]
        require(all(objects.get(k) == f["object_type"] for k in ([v] if f["type"] == "object" else v)),
                "参数引用了不可用的对象")
    op = args["operation"]
    proposal = args.get("proposal", {})
    result = {}
    if base:
        params = {k: args[k] for k in args.keys() & (CONTROL | {f["code"] for f in inherited})}
        check_inputs(base, params)
        original = builtin(base, snap, params) if op == "prepare" else interpret(fn, snap, args, params)
        if original.get("violation") or op == "compare":
            return original
        result = original["result"]
    else:
        require(op != "compare", "当前函数没有内置比较能力")
    if op == "validate" and "preferred" in proposal:
        return {"result": result}
    extra = interpret(fn, snap, args)
    if extra.get("violation"):
        return extra
    fields = extra["result"]
    if op == "prepare":
        require(set(fields) == {"facts", "instructions"} and isinstance(fields["facts"], dict)
                and isinstance(fields["instructions"], str) and fields["instructions"].strip(),
                "准备结果仅允许 facts 字典和非空 instructions 文本")
        extend(result.setdefault("facts", {}), fields["facts"])
        result["instructions"] = (result["instructions"] + "\n" if base else "") + fields["instructions"]
    else:
        summary = ((fn.get("trials", {}).get("prepare", {}).get("result") or {}).get("summary") or {})
        extend(result, fields, set(proposal) | set(summary))
    return {"result": result}


def evaluate(fn, snap, args):
    op = args.get("operation")
    require(op in ("prepare", "compare", "validate"), "须指定 prepare、compare 或 validate 操作")
    if op == "validate":
        proposal = args.get("proposal")
        require(isinstance(proposal, dict), "核验需要 proposal 对象")
        if "preferred" in proposal:
            require(proposal["preferred"] in ("domain_plan", "metric_plan") and isinstance(proposal.get("reason"), str)
                    and proposal.keys() <= {"preferred", "reason", "conflict"}, "评审与业务提案须分开")
    validate_dependencies(fn, snap)
    check_inputs(fn, args)
    output = (extension if fn["origin"] == "user" else builtin)(fn, snap, args)
    output["function"] = ref(fn)
    if op == "prepare" and output["result"] is not None and fn.get("input_fields"):
        output["result"]["input_fields"] = fn["input_fields"]
    return output
