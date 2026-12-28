"""Evaluate revision-scoped metrics over visible rows only."""
from contextlib import closing
from decimal import Decimal, ROUND_HALF_UP
from functools import lru_cache
import json
import math
import sqlite3
import subprocess
from threading import Lock

from .publications import Problem, definitions, encode, ordered, require

_COMPILE = Lock()


def compiler_request(kind):
    require(kind in {"count", "sum", "avg"}, "不支持的聚合函数")

    def expression(sql):
        return {"dialects": [{"dialect": "ANSI_SQL", "expression": sql}]}

    field = "record_key" if kind == "count" else "quantity"
    dataset = dict(name="scoped_rows", source="ontology_metric_scope", primary_key=["record_key"],
                   fields=[dict(name=k, datatype=t, expression=expression(k))
                           for k, t in (("record_key", "String"), ("quantity", "Decimal"))])
    metric = dict(name="metric_value", ai_context={}, expression=expression(f"{kind.upper()}(scoped_rows.{field})"))
    model = dict(version="0.2.0.dev0", name="ontology_model_1", datasets=[dataset], metrics=[metric])
    options = dict(measures=["scoped_rows.metric_value"], timezone="UTC", useNativeSqlPlanner=False)
    return dict(operation="compile", requestID="metric", payload=dict(model=model, options=options))


@lru_cache(maxsize=12)
def compiled(command, kind):
    data = encode(compiler_request(kind)) + "\n"
    try:
        proc = subprocess.run([command], input=data, capture_output=True, text=True, timeout=30, check=True)
        hello, output = map(json.loads, proc.stdout.splitlines()[:2])
    except (subprocess.SubprocessError, OSError, ValueError) as exc:
        raise Problem("Cube 指标编译失败，请检查本地运行环境") from exc
    require(hello.get("status") == "ready" and hello.get("protocolVersion") == 2
            and output.get("requestID") == "metric", "Cube 编译协议异常")
    require(not output.get("error"), (output.get("error") or {}).get("message", "指标编译失败"))
    result = output["result"]
    require(result.get("sql", "").strip() and not result.get("arguments"), "Cube 返回无效查询")
    return result["sql"]


def aggregate(kind, rows, command):
    if command:
        with _COMPILE:
            sql = compiled(command, kind)
        with closing(sqlite3.connect(":memory:")) as db:
            db.execute("CREATE TABLE ontology_metric_scope(record_key TEXT PRIMARY KEY, quantity DECIMAL(28,9))")
            db.executemany("INSERT INTO ontology_metric_scope VALUES(?,?)", rows)
            db.execute("PRAGMA query_only=ON")
            value = db.execute(sql).fetchone()[0] or 0
    elif kind == "count":
        value = len(rows)
    else:
        value = sum(n for _, n in rows)
        if kind == "avg" and rows:
            value /= len(rows)
    rounded = float(Decimal(str(value)).quantize(Decimal("0.000000001"), rounding=ROUND_HALF_UP))
    return int(rounded) if rounded.is_integer() else rounded


def members(snap, metric, key):
    relation = definitions(snap["models"], "links").get(metric.get("group_link_type"))
    require(relation, "此指标不支持沿关系分组")
    parent, child = ("source", "target") if relation["target"] == metric["object_type"] else ("target", "source")
    require(any(o["id"] == key and o["type"] == relation[parent] for o in snap["objects"]), "找不到分组对象", 404)
    return {edge[child] for edge in snap["links"] if edge["type"] == relation["id"] and edge[parent] == key}


def query(snap, mid, command=None, group="", filters=None):
    metric = next((m for m in snap["metrics"] if m["id"] == mid), None)
    require(metric, f"指标不存在 {mid}", 404)
    owner = definitions(snap["models"], "objects")[metric["object_type"]]
    fields = {f["name"] for f in owner["fields"]}
    effective = dict(metric.get("filters", {}))
    for k, v in (filters or {}).items():
        require(k in fields and not isinstance(v, (dict, list)), f"无效筛选字段或值 {k}")
        require(k not in effective or encode(effective[k]) == encode(v), f"不能覆盖指标固定条件 {k}")
        effective[k] = v
    allowed = members(snap, metric, group) if group else None
    rows = []
    for obj in snap["objects"]:
        if obj["type"] != owner["id"] or (allowed is not None and obj["id"] not in allowed):
            continue
        props = obj["properties"] or {}
        if any(encode(props.get(k)) != encode(v) for k, v in effective.items()):
            continue
        value = 0
        if metric["kind"] != "count":
            value = props.get(metric["field"])
            if value is None:
                continue
            require(type(value) in (str, int, float) and math.isfinite(float(value)), f"数值字段无效 {obj['id']}")
            value = float(value)
        rows.append((obj["id"], value))
    return ordered(dict(
        metric_id=mid, name=metric["name"], value=aggregate(metric["kind"], rows, command), unit=metric["unit"],
        sample_count=len(rows), data_snapshot=snap["scene"]["data_snapshot"], model_revision=snap["scene"]["revision"],
        object_refs=[key for key, _ in rows], group_object_id=group, engine="cube" if command else "python",
    ))
