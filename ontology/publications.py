"""Build immutable, content-addressed scene and domain publications."""
from datetime import datetime, timezone
from hashlib import sha256
import json
import re

from . import contracts as schema

CODE = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9_-]{0,95}")


class Problem(ValueError):
    def __init__(self, message, status=400):
        self.status = status
        super().__init__(message)


def require(ok, message, status=400):
    if not ok:
        raise Problem(message, status)


def now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def encode(value, *, sort=False):
    """The wire format escapes HTML delimiters and uses compact decimal literals."""
    text = json.dumps(value, ensure_ascii=False, allow_nan=False, separators=(",", ":"), sort_keys=sort)
    return (text.replace("&", "\\u0026").replace("<", "\\u003c").replace(">", "\\u003e")
            .replace("\u2028", "\\u2028").replace("\u2029", "\\u2029"))


def digest(value, *, sort=False):
    return sha256(encode(value, sort=sort).encode()).hexdigest()


def ordered(value):
    if isinstance(value, dict):
        return {k: ordered(v) for k, v in sorted(value.items())}
    if isinstance(value, list):
        return [ordered(v) for v in value]
    if isinstance(value, float) and value.is_integer() and abs(value) < 1e21:
        return int(value)
    return value


def decode(cls, data):
    # Typed records use declared order. Free-form maps use lexical key order.
    return cls.model_validate(ordered(data)).model_dump()


def index(items, key="id"):
    result = {}
    for item in items or []:
        value = item[key]
        require(value.strip() and value not in result, f"编码为空或重复 {value!r}")
        result[value] = item
    return result


def definitions(models, field):
    return index([row for m in models for row in m[field] or []])


def rules(scene, dataset, template):
    source = scene.get("business_rules_source", "")
    value = scene.get("business_rules")
    if source in ("", "inherit"):
        if not source and value is not None:
            source = "scene" if value.strip() else "disabled"
        elif dataset is not None:
            source, value = "dataset", dataset
        elif template is not None:
            source = "template"
        else:
            source = "none"
    if source == "template":
        require(template is not None, "所选领域模型版本没有默认业务规则")
        value = template
    elif source == "disabled":
        value = ""
    elif source == "scene":
        require(value and value.strip(), "请填写场景业务规则或选择停用")
    elif source in ("dataset", "legacy"):
        require(value is not None, "缺少来源对应的业务规则")
    elif source == "none":
        value = None
    else:
        raise Problem("业务规则来源无效")
    scene.update(business_rules=value, business_rules_source=source)


def compose(scene, models, objects, links, metrics):
    scene = decode(schema.Scene, scene)
    sid = scene["id"]
    ids = scene["model_ids"]
    available = index(models)
    require(ids and len(set(ids)) == len(ids) and set(ids) <= available.keys(), "模型编码重复或不兼容")
    selected = [available[k] for k in ids]
    kinds = definitions(selected, "objects")
    relations = definitions(selected, "links")
    valid = {k for k, rel in relations.items() if rel["source"] in kinds and rel["target"] in kinds}
    models = [dict(m, links=[l for l in m["links"] or [] if l["id"] in valid]) for m in selected]
    items = index(objects)
    rows = []
    for obj in items.values():
        if obj["type"] not in kinds:
            continue
        for field in kinds[obj["type"]]["fields"] or []:
            require(not field["required"] or (obj["properties"] or {}).get(field["name"]) is not None,
                    f"{obj['id']} 缺少必填字段 {field['name']}")
        rows.append(dict(obj, scene_id=sid))
    edges = []
    for link in index(links).values():
        rel = relations.get(link["type"])
        if rel is None:
            continue
        require(all(items.get(link[k], {}).get("type") == rel[k] for k in ("source", "target")),
                f"链接 {link['id']} 端点类型错误")
        if link["type"] in valid:
            edges.append(dict(link, scene_id=sid))
    chosen = []
    wanted = scene.get("metric_ids")
    for metric in index(metrics).values():
        owner = metric["object_type"]
        group = metric.get("group_link_type")
        if (wanted and metric["id"] not in wanted) or owner not in kinds or (group and group not in valid):
            continue
        if group:
            require(owner in (relations[group]["source"], relations[group]["target"]), "指标与分组关系不匹配")
        fields = {f["name"] for f in kinds[owner]["fields"]}
        require(metric["kind"] in ("sum", "avg", "count"), "不支持的聚合函数")
        require(metric["kind"] == "count" or metric.get("field") in fields, "指标引用了不存在的字段")
        require(set(metric.get("filters", {})) <= fields, "筛选条件引用了不存在的字段")
        chosen.append(decode(schema.Metric, dict(metric, scene_id=sid)))
    require(not wanted or len(wanted) == len(chosen), "所选指标与模型或数据不匹配")
    return dict(scene=scene, models=models, objects=rows, links=edges, metrics=chosen)


def domain(models, metrics, identifier=None):
    model = models[0]
    identifier = identifier or model["id"]
    require(CODE.fullmatch(identifier), "无效领域模板编码")
    for m in models:
        require(CODE.fullmatch(m["id"]) and m["revision"].strip() and m["name"].strip() and m["objects"],
                "领域模型须包含有效的编码、版本、名称和对象类型")
        for obj in m["objects"]:
            require(obj["name"].strip() and obj["fields"], "对象类型须包含名称和字段")
            require(all(f["type"].strip() for f in index(obj["fields"], "name").values()), "字段类型不能为空")
        require(all(l["source"].strip() and l["target"].strip() for l in m["links"] or []), "缺少关系端点")
    scene = dict(id=identifier, name=model["name"], kind="", summary=model.get("summary", ""),
                 model_ids=[m["id"] for m in models], business_rules=model.get("business_rules"),
                 metric_ids=[m["id"] for m in metrics])
    base = compose(scene, models, [], [], metrics)
    for metric in base["metrics"]:
        metric.pop("scene_id", None)
    return dict(id=identifier, revision=digest(base), base=base)


def split_model(definition):
    model = dict(definition)
    return model, model.pop("metrics", [])


def prepare(package, lookup):
    """Resolve model references, pin data before assigning scene-specific IDs."""
    pkg = decode(schema.ScenePackage, package)
    scene = pkg["scene"] or {}
    require(pkg["format_version"] == 1 and CODE.fullmatch(scene.get("id", ""))
            and scene["name"].strip() and pkg["objects"], "场景包须含有效的编码、名称和对象")
    delivery = scene.get("delivery")
    require(delivery and delivery["requirement"] and delivery["acceptance"]
            and scene["kind"] == delivery["capability"] and CODE.fullmatch(scene["kind"]), "请检查业务能力、需求和验收条件")
    models, metrics = pkg.get("models", []), pkg.get("metrics", [])
    if pkg.get("model_refs"):
        require(not models, "领域模型和模型引用只能选一种")
        defaults = []
        for ref in pkg["model_refs"]:
            model, inherited = split_model(lookup(ref["id"], ref["revision"]))
            models.append(model)
            defaults.extend(inherited)
        if not metrics:
            metrics = defaults
            if scene.get("metric_ids"):
                metrics = []
                for key in scene["metric_ids"]:
                    found = [m for m in defaults if m["id"] == key]
                    require(len(found) == 1, f"领域模型中找不到唯一的指标 {key}")
                    metrics.extend(found)
    require(models, "缺少领域模型")
    ids = list(index(models))
    keys = list(index(metrics))
    require(not scene["model_ids"] or scene["model_ids"] == ids, "场景绑定的模型与包内定义不一致")
    require(not scene.get("metric_ids") or scene["metric_ids"] == keys, "指标定义与场景引用不一致")
    scene.update(model_ids=ids, metric_ids=keys, revision="", team_id=scene.get("team_id") or
                 (delivery["team"] or {}).get("id", ""))
    kinds = definitions(models, "objects")
    relations = definitions(models, "links")
    for rel in relations.values():
        require(rel["source"] in kinds and rel["target"] in kinds, "关系端点类型不存在")
    objects, links = pkg["objects"], pkg["links"]
    for obj in objects:
        require(obj["type"] in kinds, f"对象 {obj['id']} 的类型无效")
        obj["scene_id"] = ""
        if pkg.get("model_refs"):
            filled = set()
            for field in kinds[obj["type"]]["fields"] or []:
                v = (obj["properties"] or {}).get(field["name"])
                if v is not None and (not isinstance(v, (str, list, dict)) or (v.strip() if isinstance(v, str) else v)):
                    filled.add(field["name"])
                elif field["required"]:
                    raise Problem(f"{obj['id']} 缺少字段 {field['name']}")
            require(filled, "至少需要填一个模型字段")
    for link in links or []:
        require(link["type"] in relations, f"链接 {link['id']} 的类型无效")
        link["scene_id"] = ""
    for metric in metrics:
        metric.pop("scene_id", None)
    template = domain(models, metrics, scene.get("template_id"))
    scene.update(template_id=template["id"], template_revision=template["revision"])
    rules(scene, None, template["base"]["scene"].get("business_rules"))
    scene["data_snapshot"] = "dataset-" + digest([models, objects, links, metrics or None])[:24]
    snap = compose(scene, models, objects, links, metrics)
    snap["scene"]["revision"] = digest(snap)
    return snap, template
