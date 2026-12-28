def downstream(snapshot: dict, arguments: dict) -> dict:
    """Count distinct reachable companies and check claims against that scope."""
    import re

    links = snapshot["links"]
    products = {e["target"] for e in links if e["type"] == "subject"}
    downstream = {e["target"] for e in links if e["type"] == "downstream" and e["source"] in products}
    companies = {o["id"] for o in snapshot["objects"] if o["type"] == "company"}
    candidates = companies & {e["source"] for e in links if e["type"] == "operates" and e["target"] in downstream}
    if arguments.get("closed_site_id"):
        raise ValueError("该函数不支持模拟关闭场所")
    if arguments["operation"] == "prepare":
        return {"result": {
            "facts": {"下游候选企业数": len(candidates), "全库企业数": len(companies)},
            "summary": {"candidate_count": len(candidates)},
            "delivery_fields": ["candidate_ids"],
            "instructions": "候选企业按一跳下游关系去重。不要将全库数当作候选企业数。引用全库数时请注明全库。",
            "review_instructions": "比较两份提案的范围、路径和使用价值。数字已由本体核验并单列，评审理由只陈述取舍，不能把全库口径当作下游候选。",
        }}
    if arguments["operation"] != "validate":
        raise ValueError("下游企业核算仅支持准备和核验")
    proposal = arguments["proposal"]
    if "candidate_ids" in proposal:
        ids = proposal["candidate_ids"]
        if not isinstance(ids, list) or not all(isinstance(key, str) for key in ids):
            raise ValueError("请提供完整的候选企业编码列表")
        if len(ids) != len(candidates) or set(ids) != candidates:
            raise ValueError(f"候选企业应去重后与图谱路径完全一致，共 {len(candidates)} 家，收到 {len(ids)} 条")
    text = " ".join(str(proposal.get(k, "")) for k in ("title", "rationale", "risk", "reason", "objective"))
    for match in re.finditer(r"(?<![\d.])(\d+)\s*家", text):
        # Bind a scope label to its number on either side. A juxtaposed
        # phrase such as “103家全库企业、38家候选企业” has the same meaning
        # as “全库103家，下游候选38家”. A candidate label must not inherit
        # a different scope earlier in the sentence.
        prefix, suffix = text[:match.start()], text[match.end():]
        scope = r"(?:全库|企业库总量|库内全部)"
        candidate = r"(?:下游候选|候选)"
        nearby = r"[^\d，。；、,;：:\n和与及比占]{0,8}"
        after = re.match(r"\s*[（(]?\s*" + scope, suffix)
        labels = list(re.finditer(scope + "|" + candidate, prefix[-16:]))
        label = labels[-1] if labels else None
        preceding = label.group() if label and re.fullmatch(nearby + r"[：:]?\s*$", prefix[-16:][label.end():]) else ""
        before = re.fullmatch(scope, preceding)
        tagged_candidate = (re.fullmatch(candidate, preceding) or re.match(r"\s*[（(]?\s*" + candidate, suffix))
        full = (before or after) and not tagged_candidate
        expected = len(companies) if full else len(candidates)
        if int(match[1]) != expected:
            raise ValueError(f"下游候选 {len(candidates)} 家，全库 {len(companies)} 家。仅描述候选口径或省略具体数字。")
    return {"result": {}}
