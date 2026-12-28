def transfer(snapshot: dict, arguments: dict) -> dict:
    """Verify transfers of physical copies of a single title between branches."""
    branches = {o["id"]: {"name": o["name"], **o["properties"]}
                for o in snapshot["objects"] if o["type"] == "branch"}
    copies = {o["id"]: {"name": o["name"], **o["properties"]}
              for o in snapshot["objects"] if o["type"] == "copy"}
    if not copies or not branches:
        raise ValueError("需要可见的分馆和单册记录")
    for key, branch in branches.items():
        for field in ("queue", "wait_days", "cost"):
            n = branch.get(field)
            if type(n) is not int or n < 0:
                raise ValueError(f"{key} 的 {field} 应为非负整数")
    owners, on_way = {}, {}
    for link in snapshot["links"]:
        if link["type"] not in {"held-by", "in-transit"}:
            continue
        group = owners if link["type"] == "held-by" else on_way
        key, target = link["source"], link["target"]
        if key not in copies or target not in branches or key in group:
            raise ValueError(f"单册 {key} 的所属馆或在途目的馆无效或重复")
        group[key] = target
    if set(owners) != set(copies):
        raise ValueError("每册书应有且仅有一个所属馆")
    demand = {key: row["queue"] for key, row in branches.items()}
    available = {}
    for key, copy in copies.items():
        if copy.get("status") == "在途":
            if key not in on_way or on_way[key] == owners[key]:
                raise ValueError(f"在途单册 {key} 需要明确的异馆目的地")
            demand[on_way[key]] = max(0, demand[on_way[key]] - 1)
        elif key in on_way or copy.get("status") not in ("可调拨", "留馆"):
            raise ValueError(f"单册 {key} 状态与在途关系不符")
        elif copy["status"] == "可调拨":
            available[key] = {"name": copy["name"], "source": owners[key]}
    for item in available.values():
        item["allowed"] = [k for k in branches if demand[k] and k != item["source"]]
    summary = {"库存册数": len(copies), "已在途册数": len(on_way),
               "可调拨册数": len(available), "未覆盖预约": sum(demand.values())}
    if arguments["operation"] == "prepare":
        return {"result": {
            "mapping": True, "snapshot_key": "transfer_decision", "compare": True,
            "summary": summary, "facts": {"copies": available, "branches": branches, "demand": demand},
            "instructions": "assignments 为可调拨单册 ID 到目标分馆 ID 的映射，每册只能调拨一次。"
                            "只选 allowed 的目标。demand 已扣除在途数量，不可超额。若有附加条件，须同时遵守。不可闲置仍能满足全部条件并覆盖预约的单册。"
                            "wait_days 为每册可减少的等候天数，cost 为每册调拨成本。按事实权衡，统计由函数提供。",
            "review_instructions": "比较等待时间和调拨成本。仅根据核算结果说明取舍。"
        }}

    can_add = arguments.get("_can_add")

    def verify(plan):
        if not isinstance(plan, dict):
            raise ValueError("须提交单册到分馆的调拨映射")
        remaining = demand.copy()
        cost, days = 0, 0
        for key, destination in plan.items():
            if key not in available or destination not in available[key]["allowed"]:
                raise ValueError(f"单册 {key} 不可调拨到 {destination}，请检查在途、留馆和分馆需求")
            remaining[destination] -= 1
            if remaining[destination] < 0:
                raise ValueError(f"{destination} 超出扣除在途后的需求 {demand[destination]} 册")
            cost += branches[destination]["cost"]
            days += branches[destination]["wait_days"]
        if any(k not in plan and any(remaining[d] and (not callable(can_add) or can_add(plan, k, d))
                                     for d in copy["allowed"])
               for k, copy in available.items()):
            raise ValueError("仍有可覆盖预约的余书，请补足调拨映射")
        rows = [{"id": key, "name": copy["name"],
                 "destination": branches[plan[key]]["name"] if key in plan else "留在原馆"}
                for key, copy in available.items()]
        waiting = [branches[key]["name"] + f"（{n} 人）" for key, n in remaining.items() if n]
        verified = {"调拨册数": len(plan), "调拨成本（元）": cost,
                    "减少等待（人天）": days, "尚待满足预约": sum(remaining.values()),
                    "库存册数": len(copies), "原在途册数": len(on_way)}
        return {"served": len(plan), "waiting": waiting, "verified": verified, "rows": rows,
                "summary": f"调拨 {len(plan)} 册，成本 {cost} 元，减少等待 {days} 人天，仍有 {sum(remaining.values())} 人等待。"}

    if arguments["operation"] == "compare":
        plans = arguments.get("plans")
        if not isinstance(plans, dict) or set(plans) != {"domain_plan", "metric_plan"}:
            raise ValueError("需要两份调拨清单")
        results = {key: verify(plan)["verified"] for key, plan in plans.items()}

        def destination(key):
            return {"id": key, "name": branches[key]["name"]} if key else None
        rows = [{"id": key, "name": item["name"],
                 **{p: destination(plan.get(key)) for p, plan in plans.items()}}
                for key, item in available.items()
                if plans["domain_plan"].get(key) != plans["metric_plan"].get(key)]
        return {"result": {"rows": rows, "verified": results}}
    return {"result": verify(arguments["proposal"].get("assignments"))}
