def dispatch(snapshot: dict, arguments: dict) -> dict:
    """A versioned matching operator. Job, group, constraints and units belong to the scene."""
    import re

    def check(condition, message):
        if not condition:
            raise ValueError(message)

    def number(n, label, lo=0, hi=1000000):
        check(type(n) is int and lo <= n <= hi, f"{label} 应为 {lo} 至 {hi} 的整数")
        return n

    def code(k):
        return (isinstance(k, str) and re.fullmatch(r"[a-zA-Z][a-zA-Z0-9_-]{0,62}", k)
                and k not in ("constructor", "prototype", "toString", "valueOf"))

    def props(obj, key):
        val = obj["properties"].get(key)
        check(type(val) in (bool, int, str, float), f"{obj['id']} 缺少 {key} 或字段类型无效")
        return val

    def passes(item, hub, rule):
        lhs, rhs = props(item, rule["demand"]), props(hub, rule["supply"])
        op = rule["operator"]
        if op == "requires":
            check(type(lhs) is bool and type(rhs) is bool, rule["name"] + " 需要两个布尔字段")
            return not lhs or rhs
        if op == "equals":
            return type(lhs) is type(rhs) and lhs == rhs
        check(type(lhs) in (int, float) and type(rhs) in (int, float), rule["name"] + " 需要数值")
        check(op in ("lte", "gte"), "未知的匹配运算符")
        return lhs <= rhs if op == "lte" else lhs >= rhs

    policy = snapshot["scene"]["delivery"]["dispatch"]
    op = arguments["operation"]
    unit = policy["unit"]
    limits = policy.get("checks") or []
    objects = {o["id"]: o for o in snapshot["objects"]}

    def of(t):
        return {k: o for k,o in objects.items() if o["type"] == t}

    items, hubs, origins, routes = of("job"), of("hub"), of("origin"), of("lane")
    check(1 <= len(items) <= 200 and 1 <= len(hubs) <= 30 and 1 <= len(origins) <= 80
          and 1 <= len(routes) <= 1200, "演练支持 1–200 项需求、1–30 个节点、1–80 个起点和 1–1200 条线路")
    for key in objects:
        check(code(key), "请使用字母开头且不含特殊符号的对象编码")
    edges = {"starts": {}, "departs": {}, "arrives": {}}
    for rel in snapshot["links"]:
        kind = rel["type"]
        if kind not in edges:
            continue
        k = rel["source"]
        check(k not in edges[kind], f"{k} 存在重复 {kind} 关系")
        edges[kind][k] = rel["target"]
    def exclusions(field):
        values = arguments.get(field, [])
        check(isinstance(values, list) and all(code(k) for k in values), "停用条件需为有效编码列表")
        return set(values)

    closed = exclusions("closed_hubs")
    blocked = exclusions("closed_lanes")
    check(closed.issubset(hubs) and blocked.issubset(routes), "停用条件含未发布的节点或线路")
    delay = number(arguments.get("delay_minutes", 0), "延误分钟", 0, 1440)
    budget = number(arguments.get("budget", policy["budget"]), "本轮预算", 0, 100000000)
    reserve = number(policy["reserve"], "每个节点预留量")
    locked = arguments.get("locked_assignments", {})
    check(isinstance(locked, dict), "锁定安排应为映射")

    def point(row):
        return {"name": row["name"], "x": number(props(row, "x"), "横坐标", 0, 960),
                "y": number(props(row, "y"), "纵坐标", 0, 600)}

    stops = {}
    for k, hub in hubs.items():
        amount = number(props(hub, policy["capacity"]), k + " 容量")
        check(reserve <= amount, f"预留量超过 {hub['name']} 的容量 {amount}")
        stops[k] = {**point(hub), "total": amount, "capacity": amount - reserve}
    matrix, lanes = {}, {}
    for key, route in routes.items():
        origin, target = edges["departs"].get(key), edges["arrives"].get(key)
        check(origin in origins and target in hubs, f"{key} 缺少有效的起点或终点关系")
        check((origin, target) not in matrix, f"同一对起止点仅能配置一条线路 {origin} → {target}")
        matrix[origin, target] = key
        lanes[key] = {"origin": origin, "hub": target, "name": route["name"],
                      "minutes": number(props(route, "minutes"), key + " 时长", 1, 1440),
                      "rate": number(props(route, "rate"), key + " 费率", 0, 100000),
                      "carbon": number(props(route, "carbon"), key + " 排放", 0, 100000)}

    groups = {}
    for name, item in items.items():
        origin = edges["starts"].get(name)
        check(origin in origins, f"{name} 缺少起点")
        group = props(item, policy["group"]) if policy["together"] else name
        check(code(group), f"{name} 的分组编码无效")
        if policy["together"]:
            check(group in objects and objects[group]["type"] == "group", f"{name} 的分组须引用 group 对象")
        group_info = groups.setdefault(group, {"name": objects[group]["name"], "origin": origin,
                                                "qty": 0, "priority": 0, "deadline": 1440, "members": []})
        check(group_info["origin"] == origin, f"{group} 内各项起点不同，无法合并")
        group_info["qty"] += number(props(item, policy["demand"]), name + " 用量", 1, 100000)
        group_info["priority"] = max(group_info["priority"], number(props(item, policy["priority"]), name + " 优先级", 0, 100))
        group_info["deadline"] = min(group_info["deadline"], number(props(item, policy["deadline"]), name + " 时限", 1, 1440))
        group_info["members"].append(name)
    check(len(groups) * len(stops) <= 1500, "调度规模超过单次演练的 1500 个候选组合")

    def route(job, hub):
        return lanes[job["routes"][hub]]

    def cost(job, hub):
        return job["qty"] * route(job, hub)["rate"]

    for key, job in groups.items():
        job["routes"], job["rejected"] = {}, {}
        for dest, hub in hubs.items():
            lane = matrix.get((job["origin"], dest))
            unmet = [rule["name"] for rule in limits
                     if not all(passes(items[member], hub, rule) for member in job["members"])]
            if not lane:
                unmet.append("无直达线路")
            if unmet:
                job["rejected"][dest] = unmet
            else:
                job["routes"][dest] = lane

    def reason(job, target):
        if target not in stops:
            return "未知节点"
        if target in closed:
            return "节点已停用"
        if target not in job["routes"]:
            return "、".join(job["rejected"][target])
        if job["routes"][target] in blocked:
            return "线路已中断"
        if route(job, target)["minutes"] + delay > job["deadline"]:
            return "超出时限"
        return ""

    candidates = {key: [k for k in job["routes"] if not reason(job,k)] for key, job in groups.items()}
    capacities = {key: 0 if key in closed else stop["capacity"] for key, stop in stops.items()}
    total = sum(j["qty"] for j in groups.values())
    check(total*100000 < 2**53, "合计超出可核对的数值范围")
    can_add = arguments.get("_can_add")

    def evaluate(plan, require_fill=True):
        check(isinstance(plan, dict), "请提交 assignments 对象")
        left, money, carbon, served, weighted, transit = capacities.copy(), 0, 0, 0, 0, 0
        for key, dest in locked.items():
            check(key in groups and plan.get(key) == dest, f"{key} 已锁定，不能改派或遗漏")
        for key, dest in plan.items():
            check(key in groups and isinstance(dest, str), f"{key} 不在当前分配单元中，请使用准备结果中的编码")
            job = groups[key]
            err = reason(job, dest)
            check(not err, f"{key} 不能安排到 {dest}，{err}。可考虑 {candidates[key]} 或等待")
            qty = job["qty"]
            left[dest] -= qty
            check(left[dest] >= 0, f"{dest} 容量超出 {-left[dest]} {unit}，请调整 {key}")
            money += cost(job, dest)
            check(money <= budget, f"费用 {money} 元，超出预算 {money-budget} 元")
            served += qty
            carbon += qty * route(job, dest)["carbon"]
            transit = max(transit, route(job, dest)["minutes"] + delay)
            weighted += job["priority"] * qty
        if require_fill and policy["fill"]:
            for key, job in groups.items():
                if key in plan:
                    continue
                for dest in candidates[key]:
                    if (left[dest] >= job["qty"] and money + cost(job, dest) <= budget and
                            (not callable(can_add) or can_add(plan, key, dest))):
                        raise ValueError(f"保留当前安排仍能将 {key} 追加至 {dest}，请补齐或另拟方案")
        return ({"完成量": served, "待分配量": total-served, "优先级加权量": weighted, "费用（元）": money,
                 "排放（kg）": carbon, "最长用时（分钟）": transit}, left)

    if op == "schema":
        return {"result": {}}

    if op == "prepare":
        base, remaining = evaluate(locked, False)
        # Deterministic, bounded alternatives from live edges. They are feasible
        # examples only. There is no expert ID and no preselected preference.
        alternatives = {}
        for sort in ("scarce","priority","size","count","deadline","reverse"):
            def urgency(k):
                row = groups[k]
                return {"scarce": len(candidates[k]), "priority": -row["priority"], "size": -row["qty"],
                        "count": row["qty"], "deadline": row["deadline"], "reverse": -len(candidates[k])}[sort]
            for key_fn in ("time","cost","carbon","pack"):
                ordered = sorted(groups, key=lambda k:(urgency(k),-groups[k]["priority"],-groups[k]["qty"],k))
                plan, left, money = dict(locked), remaining.copy(), base["费用（元）"]
                for key in ordered:
                    if key in plan:
                        continue
                    row = groups[key]
                    options = [k for k in candidates[key] if left[k]>=row["qty"] and money+cost(row,k)<=budget]
                    if not options:
                        continue
                    def rank(k):
                        lane = route(row,k)
                        return ({"time":lane["minutes"], "cost":lane["rate"], "carbon":lane["carbon"],
                                 "pack":left[k]-row["qty"]}[key_fn], lane["rate"], k)
                    target = min(options, key=rank)
                    left[target] -= row["qty"]
                    plan[key] = target
                    money += cost(row,target)
                totals, _ = evaluate(plan)
                alternatives[tuple(sorted(plan.items()))] = totals
        plans = []
        for metric, sign in (("完成量",-1),("优先级加权量",-1),("费用（元）",1),("最长用时（分钟）",1),("排放（kg）",1)):
            top = min(alternatives, key=lambda k:(sign*alternatives[k][metric],-alternatives[k]["完成量"],
                                                  alternatives[k]["费用（元）"],k))
            entry = {"assignments":dict(top),"核算":alternatives[top]}
            if entry not in plans:
                plans.append(entry)
        choices = {"P" + str(i): plan for i, plan in enumerate(
            sorted(plans, key=lambda p: sorted(p["assignments"].items())), 1)}
        # Send a compact domain to the experts. The detailed display payload
        # is separated from prompts and never contains executable code.
        facts = {"总量":total,"单位":unit,"本轮预算":budget,"延误分钟":delay,
                 "可用容量":capacities,"锁定":locked,"分配单元_用量_优先级_可选节点":
                 {k:[v["qty"], v["priority"], candidates[k]] for k,v in groups.items()},
                 "分配单元_抵达时限":{k:v["deadline"] for k,v in groups.items()},
                 "线路_耗时含延误_单价_单位排放":{k:[r["minutes"]+delay, r["rate"], r["carbon"]]
                                           for k,r in lanes.items()},
                 "单元到可选节点的线路":{k:{d:v["routes"][d] for d in candidates[k]} for k,v in groups.items()}}
        network = {"jobs":groups,"hubs":stops,"origins":{k:point(v) for k,v in origins.items()},
                   "lanes":lanes,"budget":budget,"delay":delay,"closed":sorted(closed),
                   "blocked":sorted(blocked),"locked":locked}
        summary = {"需求总量":total,"可用容量":sum(capacities.values()),"预算（元）":budget,
                   "carry_forward":{"closed_hubs":sorted(closed),"closed_lanes":sorted(blocked),
                                    "locked_assignments":locked}}
        return {"result":{"facts":facts, "mapping":True, "snapshot_key":"dispatch_decision",
                "summary":summary, "compare":True, "network":network, "mapping_choices":choices,
                "instructions":"优先级越大越高。mapping_choices 依据当次约束试算，无推荐顺序。"
                               "可选引用符合目标的整份映射，或另拟 assignments，以分配单元为键、节点编码为值，未安排的项省略。"
                               "不可违反时限、预算、容量、锁定及匹配条件。说明只写取舍，不写数字、编号或声称领先、最高、最低、最优。比较由系统复算。",
                "review_instructions":"根据核算指标、具体去向和需求权衡，明确指出代价。完全相同的映射无分歧。"}}

    if op == "compare":
        plans = arguments.get("plans")
        check(isinstance(plans,dict) and set(plans)=={"domain_plan","metric_plan"}, "需要两份专家映射")
        stats = {k:evaluate(plan)[0] for k,plan in plans.items()}
        def destination(k):
            return {"id":k,"name":stops[k]["name"]} if k else None
        rows = [{"id":k,"name":row["name"], **{tag:destination(p.get(k)) for tag,p in plans.items()}}
                for k,row in groups.items() if plans["domain_plan"].get(k)!=plans["metric_plan"].get(k)]
        return {"result":{"rows":rows,"verified":stats}}
    check(op in ("validate","explain"), "只支持准备、比较和核验")
    proposal = arguments["proposal"]
    text = " ".join(str(proposal.get(key, "")) for key in ("title", "rationale", "risk"))
    check(not re.search(r"最高|最低|最多|最少|最优|领先|排名第一|胜过|优于|\d+\s*(?:人|托|元|分钟|kg)", text),
          "当前只验证可行性。请删除最高、领先、最低等比较结论及数量，只写目标、取舍和风险，指标由系统复算。")
    plan = proposal.get("assignments")
    totals,left = evaluate(plan)
    if op == "explain":
        # Recompute a read-only projection for an interactive what-if view.
        # Diagnose why another group cannot be added without moving anyone.
        lines = {}
        for key, job in groups.items():
            options = {}
            if key not in plan:
                for dest in stops:
                    why = reason(job,dest)
                    if not why and left[dest] < job["qty"]:
                        why = f"容量差 {job['qty'] - left[dest]} {unit}"
                    if not why and totals["费用（元）"]+cost(job,dest)>budget:
                        why = "剩余预算不足"
                    options[dest] = why or "可追加"
            lines[key] = {"options":options, "conditions":[r["name"] for r in limits
                          if r["operator"] == "requires" and any(props(items[m],r["demand"]) for m in job["members"])]}
        return {"result":{"totals":totals,"left":left,"lines":lines}}
    rows = []
    for k,row in groups.items():
        dest = stops[plan[k]]["name"] if k in plan else "待分配"
        qty = row["qty"]
        rows.append({"id":k, "name":row["name"], "destination":dest,
                     "dimensions":{"出发地":origins[row["origin"]]["name"],"去向":dest,
                                   "分配状态":"已分配" if k in plan else "待分配", "优先级":str(row["priority"])},
                     "measures":{f"需求量（{unit}）":qty, f"待分配量（{unit}）":0 if k in plan else qty,
                                 f"已分配量（{unit}）":qty if k in plan else 0,
                                 "费用（元）":cost(row,plan[k]) if k in plan else 0,
                                 "排放（kg）":qty*route(row,plan[k])["carbon"] if k in plan else 0}})
    served = totals["完成量"]
    return {"result":{"served":served, "waiting":[v["name"] for k,v in groups.items() if k not in plan],
                       "summary":f"已分配 {served} {unit}，待分配 {total-served} {unit}。费用 {totals['费用（元）']} 元，最长 {totals['最长用时（分钟）']} 分钟。",
                       "verified":totals,"rows":rows}}

