"""Validate scenario contracts before publication, including independently enforced rules."""
from datetime import date

from .execution import MANDATORY, builtin, validate_dependencies
from .publications import CODE, definitions, index, require

BUILTIN_TYPES = {
    "service-recovery": {"milestone", "service"},
    "supply-impact": {"industry-event", "product", "company"},
    "shelter-allocation": {"household", "shelter"},
}
RELATIONS = {
    "service-recovery": {"evaluates-service": ("milestone", "service")},
    "supply-impact": {"subject": ("industry-event", "product"), "downstream": ("product", "product"),
                      "operates": ("company", "product")},
}


def short(s, size):
    return isinstance(s, str) and s.strip() and len(s) <= size


def experience(config, relations):
    require(config.get("theme", "") in ("", "teal", "amber", "indigo"), "不支持的应用配色")
    require(short(config["title"], 48) and short(config["region"], 48) and short(config["caption"], 220)
            and 1 <= len(config["roles"] or []) <= 6 and len(config.get("water", [])) <= 60, "请检查应用展示配置")
    for point in config.get("water", []):
        require(len(point) == 2 and 0 <= point[0] <= 960 and 0 <= point[1] <= 600, "示意图坐标超出范围")
    for key, role in index(config["roles"]).items():
        require(CODE.fullmatch(key) and short(role["name"], 24) and short(role["focus"], 240)
                and 1 <= len(role["questions"] or []) <= 5 and all(short(q, 120) for q in role["questions"]),
                "请检查问答角色和问题")
    paths = index(config.get("walks"), "name")
    require(len(paths) <= 8, "分析路径不能超过八条")
    for name, walk in paths.items():
        require(short(name, 48) and 1 <= len(walk["path"] or []) <= 6, "请配置 1 至 6 步的关系路径")
        point = walk["start"]
        for step in walk["path"]:
            pair = relations.get(step.removeprefix("^"))
            if pair and step.startswith("^"):
                pair = pair[::-1]
            require(pair and point == pair[0], f"分析路径 {name} 的 {step} 与类型 {point} 不匹配")
            point = pair[1]


def dispatch(config, types, snap):
    require(config and short(config["item"], 20) and short(config["unit"], 8) and short(config["destination"], 20)
            and 0 <= config["reserve"] <= 10**6 and 0 <= config["budget"] <= 10**8
            and len(config["checks"] or []) <= 12, "请检查分配规则、预留量及预算")
    job, hub = types.get("job", {}), types.get("hub", {})
    numbers = {"int", "integer", "number"}
    require(all(job.get(config[k]) in numbers for k in ("demand", "priority", "deadline"))
            and hub.get(config["capacity"]) in numbers, "需求和容量必须使用数值字段")
    if config.get("group") or config["together"]:
        require(job.get(config.get("group")) == "string", "整组分配需要文本分组字段")
    for name, rule in index(config["checks"], "name").items():
        a, b, op = job.get(rule["demand"]), hub.get(rule["supply"]), rule["operator"]
        valid = (op == "requires" and a == b == "boolean" or op == "equals" and a and a == b
                 or op in ("lte", "gte") and a in numbers and b in numbers)
        require(valid and short(name, 42), f"匹配规则 {name} 无效")
    out = builtin(MANDATORY["resource-dispatch"], snap, {"operation": "schema"})
    require(not out.get("violation"), "调度数据无效，" + out.get("violation", ""))


def workspace(config, types, snap):
    require(config and short(config["title"], 80) and 1 <= len(config["columns"] or []) <= 12
            and len(config.get("filters", [])) <= 5 and len(config.get("totals", [])) <= 3
            and 1 <= len(config["cases"] or []) <= 16, "自定义场景需设置标题、查询列和验收用例")
    fields = types.get(config["object_type"], {})
    filters, totals = config.get("filters", []), config.get("totals", [])
    used = set()
    for keys in (config["columns"], filters, totals):
        require(set(keys) <= fields.keys() and len(keys) == len(set(keys)), "查询列无效或重复")
        used.update(keys)
    require(not config.get("group_by") or config["group_by"] in filters, "分组须使用筛选字段")
    for k in [*totals, config.get("minimum_field"), config.get("sort_desc")]:
        if k:
            require(fields.get(k) == "number", "排序、下限和合计须使用数值字段")
            used.add(k)
    rows = {o["id"]: o["properties"] for o in snap["objects"] if o["type"] == config["object_type"]}
    require(rows, "视图缺少数据")
    for values in rows.values():
        for key in used:
            v = (values or {}).get(key)
            require(type(v) in {"string": (str,), "date": (str,), "number": (float, int), "boolean": (bool,)}.get(fields[key], ()),
                    f"视图数据类型不符 {key}")
            if key in filters:
                require(isinstance(v, str) and v.strip(), "筛选项必须是非空文本")
    for case in index(config["cases"], "name").values():
        expected = case["expected_ids"]
        require(expected is not None and set(expected) <= rows.keys() and len(set(expected)) == len(expected),
                "用例预期记录缺失或重复")
        require("minimum" not in case or config.get("minimum_field"), "缺少下限字段")
        require(set(case.get("expected_totals", {})) <= set(totals), "用例合计字段无效")
        for k, v in case.get("filters", {}).items():
            require(k in filters and any(r.get(k) == v for r in rows.values()), "用例引用了不存在的筛选值")


def binding(snap, registry):
    scene = snap["scene"]
    d = scene.get("delivery") or {}
    fn = registry.bound(scene, optional=True)
    if fn:
        validate_dependencies(fn, snap)
    discussion = d.get("discussion", {})
    require(not {"domain_focus", "metric_focus", "closed_site_id"}.intersection(discussion)
            and all(len(discussion.get(k, "")) <= 1200 for k in ("topic", "criteria")), "请检查协商设置，移除固定的专家观点和关闭场所")


def delivery(snap, registry):
    scene = snap["scene"]
    kind = scene["kind"]
    d = scene.get("delivery")
    if not d:
        return
    require(d["capability"] == kind, "场景与交付能力不一致")
    binding(snap, registry)
    team = d["team"]
    if team:
        ids = team.get("agent_ids")
        require(isinstance(team.get("id"), str) and CODE.fullmatch(team["id"])
                and isinstance(ids, list) and ids and all(isinstance(i, str) and CODE.fullmatch(i) for i in ids)
                and len(ids) == len(set(ids)) and isinstance(d["agents"], list)
                and all(isinstance(a, dict) and isinstance(a.get("id"), str) for a in d["agents"])
                and all(CODE.fullmatch(i) for i in index(d["agents"])),
                "团队或成员编码无效或重复")
    else:
        require(CODE.fullmatch(scene.get("team_id", "")), "请选择团队")
    types = {k: {f["name"]: f["type"] for f in o["fields"]} for k, o in definitions(snap["models"], "objects").items()}
    links = {k: (r["source"], r["target"]) for k, r in definitions(snap["models"], "links").items()}
    if d.get("experience"):
        experience(d["experience"], links)
    if kind == "resource-dispatch":
        require("workspace" not in d, "调度场景不能用列表替代")
        return dispatch(d.get("dispatch"), types, snap)
    require("dispatch" not in d, "此业务类型不能执行分配规则")
    if kind not in BUILTIN_TYPES:
        return workspace(d.get("workspace"), types, snap)
    require("workspace" not in d, "内置能力须保留专用交互与验收")
    require(BUILTIN_TYPES[kind] <= {o["type"] for o in snap["objects"]}, "缺少所需类型的实例")
    for k, pair in RELATIONS.get(kind, {}).items():
        require(links.get(k) == pair, f"请检查关系 {k} 的起止类型")
    if kind == "shelter-allocation" and "eligible" in links:
        require(links["eligible"] == ("household", "shelter"), "可用关系必须从家庭指向安置点")
    outgoing = {(l["source"], l["type"]) for l in snap["links"]}
    for obj in snap["objects"]:
        typ, key, data = obj["type"], obj["id"], obj["properties"] or {}
        if kind == "service-recovery" and typ == "milestone":
            raw = data.get("date", "")
            require(len(raw) == 10 and date.fromisoformat(raw).isoformat() == raw
                    and all(isinstance(data.get(f), str) and data[f].strip() for f in ("status", "detail"))
                    and (key, "evaluates-service") in outgoing, f"评估记录 {key} 缺少日期、状态或关联服务")
        if kind == "supply-impact" and typ == "industry-event":
            require((key, "subject") in outgoing, f"事件 {key} 缺少涉及产品")
        if kind == "shelter-allocation" and typ in ("household", "shelter"):
            require(type(data.get("accessible")) is bool, "accessible 必须为布尔值")
            limits = {"capacity": 0} if typ == "shelter" else {"people": 1, "priority": 0}
            for field, minimum in limits.items():
                n = data.get(field)
                require(type(n) in (int, float) and minimum <= n < 2**53 and n == int(n), f"{key} 的 {field} 必须是整数")
