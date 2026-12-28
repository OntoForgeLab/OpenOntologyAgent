def allocation(snapshot: dict, arguments: dict) -> dict:
    """Compute the feasible domain from the published graph, or verify a proposed mapping."""
    from itertools import combinations, product
    from math import prod
    import json
    import re

    # Recompute from the complete set, including the old single-site input.
    closure = arguments.get("closed_site_ids", [])
    if not isinstance(closure, list) or not all(isinstance(key, str) and key for key in closure):
        raise ValueError("停用场所须为场所编码列表")
    single = arguments.get("closed_site_id")
    if single is not None and not isinstance(single, str):
        raise ValueError("停用场所编码须为文本")
    closed_ids = sorted(set(closure) | ({single} if single else set()))
    closed = closed_ids[0] if len(closed_ids) == 1 else None
    sites = {s["id"]: s for s in snapshot["objects"] if s["type"] == "shelter"}
    if not set(closed_ids).issubset(sites):
        raise ValueError("任务条件引用的安置点不存在")
    available = {key: {"name": row["name"], "capacity": row["properties"]["capacity"], "accessible": row["properties"]["accessible"]}
                 for key, row in sites.items() if key not in closed_ids}
    eligible = {(e["source"], e["target"]) for e in snapshot["links"] if e["type"] == "eligible"}
    homes = {}
    for row in snapshot["objects"]:
        if row["type"] != "household":
            continue
        props = row["properties"]
        homes[row["id"]] = {
            "name": row["name"], "people": props["people"], "priority": props["priority"],
            "accessible": props["accessible"],
            "allowed": [key for key, site in available.items()
                        if (not eligible or (row["id"], key) in eligible)
                        and (not props["accessible"] or site["accessible"])],
        }
    demand = sum(h["people"] for h in homes.values() if h["accessible"])
    capacity = sum(s["capacity"] for s in available.values() if s["accessible"])
    locked = arguments.get("locked_assignments", {})
    if not isinstance(locked, dict):
        raise ValueError("保留安排须提交家庭到安置点的映射")
    remaining = {key: site["capacity"] for key, site in available.items()}
    for key, site in locked.items():
        if key not in homes or site not in homes[key]["allowed"]:
            raise ValueError(f"原安排 {key} 无法保留在 {site}，需确认解除锁定或重新指定去向")
        remaining[site] -= homes[key]["people"]
        if remaining[site] < 0:
            raise ValueError(f"保留安排超出 {site} 容量，请调整锁定名单")
        homes[key]["allowed"] = [site]

    if arguments["operation"] == "prepare":
        if len(homes) <= 10 and len(available) <= 8:
            for key, site in available.items():
                ids = [k for k, h in homes.items() if key in h["allowed"]]
                full, partial = [], []
                for n in range(1, len(ids) + 1):
                    for group in combinations(ids, n):
                        spare = site["capacity"] - sum(homes[k]["people"] for k in group)
                        if spare == 0:
                            full.append(group)
                        elif spare > 0 and all(homes[k]["people"] > spare for k in ids if k not in group):
                            partial.append({"group": group, "spare": spare})
                if len(full) + len(partial) <= 30:
                    site["exact_fill_groups"] = full
                    site["partial_groups"] = partial
        carry = {"closed_site_ids": closed_ids, "locked_assignments": locked}
        summary = {"closed": closed, "closed_ids": closed_ids, "closed_site_ids": closed_ids,
                   "site": "、".join(sites[key]["name"] for key in closed_ids) or None,
                   "carry_forward": carry,
                   "need": demand, "capacity": capacity, "gap": max(0, demand - capacity)}
        levels = sorted({h["priority"] for h in homes.values()}, reverse=True)
        facts = dict(summary, homes=homes, sites=available, locked_assignments=locked,
                     priority_high_to_low=[{"level": n, "households": [k for k,h in homes.items() if h["priority"] == n]} for n in levels],
                     total_people=sum(h["people"] for h in homes.values()),
                     total_capacity=sum(s["capacity"] for s in available.values()))
        return {"result": {
            "facts": facts, "summary": summary, "mapping": True, "snapshot_key": "shelter_decision",
            "validate_review": True, "compare": True,
            "review_instructions": "核对实际去向与入住人数。登记优先级从高到低依次为 " + " > ".join(map(str, levels)) +
                "。按 comparison 的核算结果独立权衡。登记顺序和服务人数都是参考，未指定谁更重要。reason 只谈两方案的差异、取舍及原因，限八十字，明细另行展示。",
            "instructions": "assignments 只写已入住家庭 ID 到安置点 ID 的映射，等待家庭必须省略。保留 locked_assignments 中的全部安排。gap 仅指无障碍名额，另看总人数 total_people 和总容量 total_capacity。逐户核对 allowed、人数、容量和无障碍条件。"
                            "家庭不可拆分。若有附加条件，须同时遵守。不要遗漏仍能满足全部条件的整户。exact_fill_groups 为满员组合，partial_groups 为留有空床但放不下另一整户的组合。"
                            "两者仅供核算容量，未考虑附加条件。登记优先级数字越大等级越高。请自行权衡。文字只写原则和风险，不写具体数字、编号、名单、余量或算式，系统单独列出统计。",
        }}

    proposal = arguments.get("proposal", {})
    if arguments["operation"] == "compare" or "preferred" in proposal:
        # Reviewers may disagree about values. Their factual comparisons must
        # still be consistent with the two checked mappings.
        plans = arguments.get("plans")
        if (not isinstance(plans, dict) or set(plans) != {"domain_plan", "metric_plan"} or
                any(not isinstance(plan, dict) or not set(plan).issubset(homes) for plan in plans.values())):
            raise ValueError("需要两份已核验的逐户名单")
        for plan in plans.values():
            allocation(snapshot, {**arguments, "operation": "validate", "proposal": {"assignments": plan}})
        totals = {key: sum(homes[h]["people"] for h in plan) for key, plan in plans.items()}
        counts = {key: len(plan) for key, plan in plans.items()}
        left, right = plans
        groups = {k: sorted(set(plans[k]) - set(plans[other])) for k, other in ((left, right), (right, left))}
        levels = sorted({h["priority"] for h in homes.values()}, reverse=True)
        order = " > ".join(map(str, levels))
        facts = {"安置人数": totals, "安置户数": counts, "登记优先级从高到低": order,
                 "仅该方案安置的家庭": {k: [{"家庭": h, "人数": homes[h]["people"], "登记优先级": homes[h]["priority"]}
                                           for h in ids] for k, ids in groups.items()}}
        higher = None
        if len(groups[left]) == len(groups[right]) == 1:
            a, b = groups[left][0], groups[right][0]
            if homes[a]["priority"] != homes[b]["priority"]:
                higher, lower = (left, right) if homes[a]["priority"] > homes[b]["priority"] else (right, left)
                high, low = groups[higher][0], groups[lower][0]
                facts["登记顺序比较"] = f"{high} 的登记优先级高于 {low}。{higher} 安排了顺位较高的家庭，{lower} 安排了顺位较低的家庭。"
        if totals[left] != totals[right]:
            facts["安置人数更多的方案"] = max(totals, key=totals.get)
        if arguments["operation"] == "compare":
            def destination(site):
                return {"id": site, "name": available[site]["name"]} if site else None
            facts["rows"] = [
                {"id": key, "name": home["name"], "people": home["people"],
                 "priority": home["priority"], "accessible": home["accessible"],
                 left: destination(plans[left].get(key)), right: destination(plans[right].get(key))}
                for key, home in homes.items() if plans[left].get(key) != plans[right].get(key)
            ]
            return {"result": facts}
        reason = proposal.get("reason")
        if not isinstance(reason, str):
            raise ValueError("评审须提供理由")
        chosen = proposal["preferred"]
        if chosen not in plans:
            raise ValueError("评审须选择其中一份已核验名单")
        other = next(key for key in plans if key != chosen)
        for label, values in (("人数", totals), ("户数|家庭数", counts)):
            if values[chosen] <= values[other] and re.search(
                    rf"{chosen}[^，。；]{{0,15}}(?:{label})[^，。；]{{0,8}}(?:更多|更高|优于|超过|领先)", reason):
                raise ValueError(f"请核对后重新判断。各方案核验人数 {totals}，核验户数 {counts}。仅讨论有效取舍。")
        if higher:
            reverse = rf"{re.escape(low)}[^，。；]{{0,14}}(?:高于|优于|先于)[^，。；]{{0,6}}{re.escape(high)}"
            if re.search(reverse, reason) or (chosen != higher and re.search(
                    r"(?:优先级|顺位)[^，。；]{0,6}(?:更高|更优|较高|高于)|(?:保障|安置|照顾)[^，。；]{0,5}高(?:优先级|顺位)", reason)
                    and not re.search(r"虽|放弃|牺牲|未能|等待|但|让位", reason)):
                raise ValueError(f"登记优先级 {order}。{facts['登记顺序比较']}各方案人数 {totals}。请据实说明取舍。")
        return {"result": {}}
    assignments = proposal.get("assignments")
    if not isinstance(assignments, dict):
        raise ValueError("须提交逐户名单")
    violation = ""
    for key, site in locked.items():
        if assignments.get(key) != site:
            violation = f"{key} 的原安排已锁定在 {site}，不能更改或省略"
            break

    left = {k: site["capacity"] for k, site in available.items()}
    served = 0
    for key, site in assignments.items():
        if key not in homes or site not in homes[key]["allowed"]:
            violation = f"{key} 无法入住 {site}，只能使用 allowed 中的开放安置点"
            break
        count = homes[key]["people"]
        left[site] -= count
        served += count
    for site, spare in left.items():
        if not violation and spare < 0:
            capacity = available[site]["capacity"]
            group = "、".join(f"{key}({homes[key]['people']}人)" for key, dest in assignments.items() if dest == site)
            violation = f"{site} 超出容量 {-spare} 人。容量 {capacity} 人，上次安排 {group}，共 {capacity - spare} 人"
            break
    # The trusted runner may supply a callable. Plain JSON values cannot relax a check.
    can_add = arguments.get("_can_add")
    waiting = []
    for key, home in homes.items():
        if key in assignments:
            continue
        choices = [s for s in home["allowed"] if left[s] >= home["people"]]
        if not violation and callable(can_add):
            choices = [s for s in choices if can_add(assignments, key, s)]
        if not violation and choices:
            violation = f"{key} 仍有可入住的安置点 {choices}，不能无故闲置名额"
        waiting.append(home["name"])
    if violation:
        # On failure show near alternatives for small instances. The model
        # must resubmit its own choice and pass every constraint again.
        hint = ""
        if not callable(can_add) and len(homes) <= 10 and prod(len(h["allowed"]) + 1 for h in homes.values()) <= 25000:
            nearest = []
            for choices in product(*[h["allowed"] + [None] for h in homes.values()]):
                plan = {key: dest for key, dest in zip(homes, choices) if dest}
                if any(plan.get(key) != site for key, site in locked.items()):
                    continue
                space = {s: row["capacity"] for s, row in available.items()}
                for key, dest in plan.items():
                    space[dest] -= homes[key]["people"]
                if any(n < 0 for n in space.values()) or any(
                        space[s] >= h["people"] for key, h in homes.items() if key not in plan for s in h["allowed"]):
                    continue
                changes = sum(plan.get(key) != assignments.get(key) for key in homes)
                nearest.append((changes, plan))
            # The retry message is capped at 300 characters. Send only whole
            # assignments objects so the expert can use one without transposing it.
            prefix = "。可行 assignments 示例（任选或另拟）："
            for _, plan in sorted(nearest, key=lambda item: item[0])[:2]:
                example = json.dumps(plan, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
                candidate = (hint + "；" if hint else prefix) + example
                if len(violation + candidate) <= 300:
                    hint = candidate
                elif not hint and len("名单无效" + candidate) <= 300:
                    violation, hint = "名单无效", candidate
        raise ValueError(violation + hint)
    text = " ".join(str(proposal.get(key, "")) for key in ("title", "rationale", "risk", "objective"))
    if re.search(r"\d+\s*(?:户|人|床|个名额|张床)", text):
        raise ValueError("请省略文字中的人数、户数和床位数，只在 assignments 中提交去向。统计由本体函数统一计算。")
    levels = {}
    for home in assignments:
        level = str(homes[home]["priority"])
        levels[level] = levels.get(level, 0) + 1
    return {"result": {"served": served, "waiting": waiting,
                       "rows": [{"id": key, "name": home["name"], "destination": available[assignments[key]]["name"] if key in assignments else "待安置"}
                                for key, home in homes.items()],
                       "verified": {"已安置人数": served, "已安置户数": len(assignments),
                                    "按登记优先级统计入住户数": levels, "各场所剩余名额": left},
                       "summary": f"安置 {len(assignments)} 户、{served} 人。待安置 {'、'.join(waiting) or '无'}。"}}
