"""Compatibility for tasks created before model-based discussion was available."""


def shortage(snapshot, drill=False):
    sites = [s for s in snapshot["objects"] if s["type"] == "shelter" and s["properties"]["accessible"]]
    demand = sum(h["properties"]["people"] for h in snapshot["objects"]
                 if h["type"] == "household" and h["properties"]["accessible"])
    closed = max(sites, key=lambda s: (s["properties"]["capacity"], s["id"]), default=None) if drill else None
    capacity = sum(s["properties"]["capacity"] for s in sites if s is not closed)
    if drill and (not closed or demand <= capacity):
        raise ValueError("该版本模拟关闭最大无障碍安置点后仍未形成缺口，请使用常规任务。")
    if demand <= capacity:
        return None
    return {"closed": closed["id"] if closed else None, "site": closed["name"] if closed else None,
            "need": demand, "capacity": capacity, "gap": demand - capacity}


def proposal(snapshot, constraint, policy, agent):
    homes = [row for row in snapshot["objects"] if row["type"] == "household"]
    sites = {row["id"]: row["properties"] for row in snapshot["objects"]
             if row["type"] == "shelter" and row["id"] != constraint["closed"]}
    eligible = {(e["source"], e["target"]) for e in snapshot["links"] if e["type"] == "eligible"}
    remaining = {k: s["capacity"] for k, s in sites.items()}

    def rank(home):
        p = home["properties"]
        order = (-p["priority"], -p["people"]) if policy == "priority" else (p["people"], -p["priority"])
        return (not p["accessible"], *order, home["id"])

    assignments, waiting = {}, []
    served = 0
    for home in sorted(homes, key=rank):
        p = home["properties"]
        choices = [key for key, site in sites.items()
                   if (not eligible or (home["id"], key) in eligible)
                   and (not p["accessible"] or site["accessible"]) and remaining[key] >= p["people"]]
        if not choices:
            waiting.append(home["name"])
            continue
        chosen = min(choices, key=lambda key: (sites[key]["accessible"], remaining[key], key))
        assignments[home["id"]] = chosen
        remaining[chosen] -= p["people"]
        served += p["people"]
    title, risk = {
        "priority": ("登记优先级优先", "同级先安置大家庭，小家庭可能等待。"),
        "small": ("小家庭优先", "同等人数按登记优先级安排，优先级高的大家庭可能等待。"),
    }[policy]
    return {"id": policy, "title": title, "producer": agent["id"], "proposer": agent["name"],
            "rationale": f"先保障无障碍家庭。可安置 {len(assignments)} 户、{served} 人。待安置 {'、'.join(waiting) or '无'}。",
            "risk": risk, "assignments": assignments, "served": served, "waiting": waiting}


def arbitrate_legacy(store, run):
    # Only old saved plans contain the two historical fixed policy tasks.
    proposal = store.latest_artifact(run["id"],"metrics")
    if not proposal or not proposal["content"].get("requires_decision"):
        return False
    observation = [item for item in store.conflicts(run["id"]) if item["status"] != "superseded"]
    if observation and observation[-1]["status"] == "decided":
        return False
    constraint = proposal["content"].get("shortage")
    if not observation and constraint:
        options = [store.latest_artifact(run["id"], key)["content"] for key in ("priority","small")]
        title = (f"模拟关闭{constraint['site']}，" if constraint["site"] else "") + (
            f"无障碍需求 {constraint['need']} 人，可用 {constraint['capacity']} 个名额，缺 {constraint['gap']} 个")
        conflict_id = store.conflict(run["id"], title, options)
    elif not observation:
        conflict_id = store.conflict(run["id"],"无障碍安置需求超过可用名额",[
            {"id":"separate","title":"优先保障已登记的无障碍需求","rationale":"按家庭优先级和设施条件分配，对剩余缺口登记补位。","risk":"部分家庭需要等候"},
            {"id":"exclude","title":"提交人工复核缺口","rationale":"由协调人员复核容量和服务条件。","risk":"需要后续确认"},
        ])
    else:
        conflict_id = observation[-1]["id"]
    if run["decision_mode"] == "rule":
        store.decide(run["id"],conflict_id,{"option_id":"priority" if constraint else "separate","rationale":"按已登记条件保障无障碍需求","operator":"rule-arbiter"})
        return False
    store.update_run(run["id"],status="waiting_decision")
    return True
