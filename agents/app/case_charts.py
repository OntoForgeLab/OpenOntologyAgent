"""Read-only chart algebra shared with the offline verifier (standard library only).

The designer chooses dimensions and measures. Totals, labels and record ids
come from the versioned result or a path in the published ontology.
"""

from collections import defaultdict
import math


def comparison_record(decision, offers, votes):
    """Project public fields only, in fixed order regardless of completion order."""
    allowed = ("id", "proposer", "title", "objective", "rationale", "risk", "verified", "assignments", "assignment_ref")
    plans = [{k: offers[key][k] for k in allowed if k in offers[key]}
             for key in ("domain_plan", "metric_plan")]
    return {
        "decision": {k: decision[k] for k in ("option_id", "operator", "based_on", "rationale") if k in decision},
        "plans": plans,
        "votes": {key: votes.count(key) for key in ("domain_plan", "metric_plan")} if votes else {},
    }


def chart_axes(snapshot):
    axes = {}
    types = {t["id"]: t["name"] for m in snapshot["models"] for t in m["objects"]}
    objects = {o["id"]: o for o in snapshot["objects"]}

    def add(label, rows, measures):
        if len(rows) < 2 or len(rows) > 60 or sum(len(values) for values in rows.values()) > 4000:
            return
        records = []
        for name, items in sorted(rows.items()):
            values = {"count": len(items)}
            for key in measures:
                values[key] = sum(fields[key] for fields in items.values())
            records.append({"category": name, "ids": sorted(items), "values": values})
        axis = "G" + str(len(axes) + 1)
        axes[axis] = {"label": label, "measures": {"count": "记录数", **measures}, "rows": records}

    checked = (snapshot.get("verified_delivery") or {}).get("candidate", {}).get("rows", [])
    if checked and all(
        isinstance(r, dict)
        and r.get("id") in objects
        and isinstance(r.get("dimensions"), dict)
        and isinstance(r.get("measures"), dict)
        for r in checked
    ):
        valid = [
            k
            for k in sorted(checked[0]["measures"])
            if all(
                type(r["measures"].get(k)) in {int, float}
                and 0 <= r["measures"][k] <= 10**14
                and math.isfinite(r["measures"][k])
                for r in checked
            )
        ]
        measures = {f"M{i}": name for i, name in enumerate(valid[:10], 1)}
        for dimension in sorted(checked[0]["dimensions"])[:12]:
            grouped = defaultdict(dict)
            for row in checked:
                label = str(row["dimensions"].get(dimension, "未注明"))
                grouped[label][row["id"]] = {code: row["measures"][name] for code, name in measures.items()}
            add("采用方案 · " + dimension, grouped, measures)

    edges = defaultdict(set)
    for edge in snapshot.get("links") or []:
        a, b, rel = edge["source"], edge["target"], edge["type"]
        if a in objects and b in objects:
            edges[(rel, a)].add(b)
            edges[("^" + rel, b)].add(a)
    experience = snapshot["scene"]["delivery"].get("experience") or {}
    for walk in experience.get("walks", []):
        frontier = {key for key, o in objects.items() if o["type"] == walk["start"]}
        for step in walk["path"][:-1]:
            frontier = {neighbor for key in frontier for neighbor in edges[step, key]}
        if not frontier or len(frontier) > 500:
            continue
        last = walk["path"][-1]
        detail = {k: edges[last, k] for k in frontier}
        reverse = defaultdict(set)
        for key, neighbors in detail.items():
            for neighbor in neighbors:
                reverse[neighbor].add(key)
        if not reverse:
            continue
        typ = types[objects[min(frontier)]["type"]]
        dest = types[objects[min(reverse)]["type"]]
        coverage = defaultdict(dict)
        density = defaultdict(dict)
        for k in sorted(frontier):
            title = objects[k]["name"]
            for target in detail[k]:
                coverage[title][target] = {}
            if not detail[k]:
                coverage.setdefault(title, {})
        for k, neighbors in reverse.items():
            density[f"关联 {len(neighbors)} 个{typ}"][k] = {}
        add(f"{walk['name']} · 各{typ}关联的{dest}数（组内去重）", coverage, {})
        add(f"{walk['name']} · 按关联{typ}数量对{dest}分组", density, {})
    return axes


def chart_prompt(axes):
    return {
        key: {
            "label": item["label"],
            "measures": item["measures"],
            "categories": [row["category"] for row in item["rows"][:12]],
        }
        for key, item in axes.items()
    }


def compile_charts(axes, specs):
    used = set()
    charts = []
    if not isinstance(specs, list) or len(specs) != min(len(axes), 2) or not specs:
        raise ValueError("请按要求选择分析图表的数量")
    for spec in specs:
        if (
            not isinstance(spec, dict)
            or set(spec) != {"axis", "measure", "style", "sort"}
            or not all(isinstance(v, str) for v in spec.values())
        ):
            raise ValueError("每张图需要 axis、measure、style、sort 四个文本字段")
        key, measure = spec["axis"], spec["measure"]
        if key not in axes or key in used:
            raise ValueError("axis 必须是不同的可用维度编号")
        if measure not in axes[key]["measures"]:
            raise ValueError("measure 不属于所选维度的可用指标")
        if spec["style"] not in ("bars", "dots", "columns"):
            raise ValueError("style 只能选 bars、dots、columns")
        if spec["sort"] not in ("asc", "desc"):
            raise ValueError("sort 只能选 asc 或 desc")
        used.add(key)
        axis = axes[key]
        scope, _, group = axis["label"].partition(" · ")
        measure_name = axis["measures"][measure]
        title = group if scope != "采用方案" else f"按{group}查看{measure_name}"
        sign = -1 if spec["sort"]=="desc" else 1
        rows = [{"label": r["category"], "value": r["values"][measure], "ids": r["ids"]} for r in axis["rows"]]
        charts.append(
            {
                **spec,
                "dimension": axis["label"],
                "metric": measure_name,
                "title": title,
                "rows": sorted(rows, key=lambda row: (sign*row["value"], row["label"])),
            }
        )
    return charts
