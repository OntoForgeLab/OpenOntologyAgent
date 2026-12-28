"""Check published function references against source bytes without executing them."""
from hashlib import sha256
import json
from pathlib import Path
import re

_ROOT = Path(__file__).resolve().parents[1]
_DIRECTORY = "ontology/functions/"
_REQUIRED = {"code", "revision", "scene_id", "version", "source_sha256", "name", "description", "status",
             "content", "params", "capability", "origin"}
_OPTIONAL = {"base_function", "mandatory", "input_fields", "dependencies"}


def _check(ok, message):
    if not ok:
        raise ValueError(message)


def _ref(binding):
    _check(isinstance(binding, dict) and binding.keys() == {"code", "revision"}
           and isinstance(binding["code"], str) and re.fullmatch(r"[a-zA-Z_][a-zA-Z0-9_]{0,63}", binding["code"])
           and isinstance(binding["revision"], str) and re.fullmatch("[0-9a-f]{64}", binding["revision"]),
           "函数引用或版本不合法")
    return binding["code"], binding["revision"]


def user_revision(definition):
    # Match the canonical on-disk representation of published functions.
    # The only numbers in this definition are integer parameter positions.
    fields = {k: v for k, v in definition.items() if k not in {"revision", "version", "status", "trials"}}
    text = json.dumps(fields, ensure_ascii=False, allow_nan=False, sort_keys=True, separators=(",", ":"))
    for character in "<>&\u2028\u2029":
        text = text.replace(character, f"\\u{ord(character):04x}")
    return sha256(text.encode()).hexdigest()


def verify_binding(ref, files=None, *, definition=None, scene_id=None, capability=None):
    """Use packaged sources when verifying a ZIP, local sources for a standalone replay."""
    if ref is None:
        _check(definition is None, "任务未绑定函数却包含函数定义")
        return

    def read(name):
        path = _DIRECTORY + name
        return files[path] if files is not None else (_ROOT / path).read_bytes()

    registry = json.loads(read("registry.json"))
    archive = json.loads(read("versions.json"))
    code, version = _ref(ref)
    if definition is not None:
        d = definition
        _check(isinstance(d, dict) and _REQUIRED <= d.keys() <= _REQUIRED | _OPTIONAL,
               "自建函数定义缺少必要字段或包含调试等额外数据")
        _check(d["origin"] == "user" and d["status"] == "published" and type(d["version"]) is int
               and d["version"] > 0 and d["scene_id"] == scene_id and scene_id
               and d["capability"] and (capability is None or d["capability"] == capability)
               and d["code"] == code and d["revision"] == version, "自建函数未发布或与场景绑定不符")
        _check(not any(f["code"] == code for f in registry + archive), "自建函数不能替换内置函数编码")
        _check(isinstance(d["content"], str) and 0 < len(d["content"].encode()) <= 32768
               and sha256(d["content"].encode()).hexdigest() == d["source_sha256"], "自建函数源码摘要不符")
        _check(user_revision(d) == version, "自建函数定义版本摘要不符")
        capability = d["capability"]
        required = next((f for f in registry if f["capability"] == capability and f.get("mandatory")), None)
        if not required:
            _check("base_function" not in d, "该业务能力未声明内置必检函数")
            return
        _check(isinstance(d.get("base_function"), dict) and d["base_function"].get("code") == required["code"],
               "缺少对应的内置必检函数")
        code, version = _ref(d["base_function"])

    def matches(entry):
        return (entry["code"] == code and entry["status"] == "published"
                and (capability is None or entry["capability"] == capability))

    if any(matches(f) for f in registry) and sha256(read(code + ".py")).hexdigest() == version:
        return
    _check(any(matches(f) and f["revision"] == version == sha256(f["content"].encode()).hexdigest()
               for f in archive), "交付包缺少对应函数版本")


def verify_scene_binding(scene, agent, files=None):
    delivery = scene.get("delivery") or {}
    ref = (delivery.get("validation") or {}).get("function")
    legacy = (delivery.get("discussion") or {}).get("function")
    _check(not (ref and legacy and ref != legacy), "场景引用了两个不同函数版本")
    ref = ref if ref is not None else legacy
    if "validation" in agent:
        _check(agent["validation"] == ({"function": ref} if ref else None), "运行清单与场景绑定不符")
    verify_binding(ref, files, definition=agent.get("function_definition"),
                   scene_id=scene["id"], capability=scene["kind"])
    return ref
