"""Run a domain expert against the read-only tools of the published scene."""

from collections import Counter
import json
import re

from .prompt_templates import expert_messages
from .model_gateway import EmptyCompletion


SNAPSHOT = "ontology_get_snapshot"
OBJECTS = "ontology_query_objects"
RELATED = "ontology_get_related"
MAX_ROUNDS = 10
MAX_TOOL_CALLS = 72
MAX_BATCH = 16


def available_tools(agent):
    required = {SNAPSHOT, OBJECTS, RELATED}
    if not required.issubset(agent.get("tools", [])):
        raise ValueError("验收失败，领域专家缺少快照、对象或关系查询工具")
    return {
        OBJECTS: {"type": "已发布的对象类型 ID", "q": "可选，匹配对象名称或 ID 的文本"},
        RELATED: {"object_id": "已发布且实际查到的对象 ID"},
    }


def model_catalog(snapshot):
    counts = Counter(row["type"] for row in snapshot.get("objects", []))
    return [
        {"type": item["id"], "name": item["name"], "count": counts[item["id"]]}
        for model in snapshot.get("models", []) for item in model.get("objects", [])
    ]


def object_cards(rows):
    cards = []
    # Large lists expose every selectable ID. A narrower follow-up query can retrieve its fields.
    detail_count = len(rows) if len(rows) <= 12 else 3
    for index, row in enumerate(rows):
        card = {"id": row["id"], "name": row["name"]}
        if index < detail_count:
            card["fields"] = {
                key: value[:240] if isinstance(value, str) else value
                for key, value in (row.get("properties") or {}).items()
                if value is None or isinstance(value, (str, int, float, bool))
            }
        cards.append(card)
    return cards


def selected_ids(value, known, label):
    if value in (None, "", []):
        return []
    if isinstance(value, str):
        values = [value] if value in known else re.split(r"\s*[,，]\s*", value)
    else:
        values = value if isinstance(value, list) else []
    if not values or any(not isinstance(key, str) or key not in known for key in values):
        raise ValueError(f"{label} 含有未查询的 ID；可从 {sorted(known)[:8]} 选取或省略")
    return list(dict.fromkeys(values))


class DomainEvidence:
    def __init__(self, snapshot):
        self.models = snapshot["models"]
        catalog = model_catalog(snapshot)
        self.types = {item["type"] for item in catalog}
        self.queried = {}
        self.checked = {}
        self.visible_ids = set()
        self.executed = set()
        self.observations = [{"tool": SNAPSHOT, "types": catalog}]

    def validate_call(self, action, tools):
        if not isinstance(action, dict):
            raise ValueError("calls 中每项须有 tool 和 arguments")
        name, args = action.get("tool"), action.get("arguments")
        if not isinstance(name, str) or name not in tools:
            raise ValueError("请选择可用的本体查询工具")
        if not isinstance(args, dict) or set(args) - set(tools[name]):
            raise ValueError(f"{name} 的参数与工具定义不符")
        if not all(isinstance(v, str) for v in args.values()):
            raise ValueError("查询参数须为字符串")
        if name == OBJECTS and args.get("type") not in self.types:
            raise ValueError("先从快照目录选取实际的对象类型 ID")
        if name == RELATED and args.get("object_id") not in self.visible_ids:
            raise ValueError("先查对象实例，再用查询结果中的对象 ID 查关联")
        return name, args

    def remember(self, name, args, result):
        if name == OBJECTS:
            rows = result.get("objects") if isinstance(result, dict) else result
            if not isinstance(rows, list) or any(row["type"] != args["type"] for row in rows):
                raise RuntimeError("本体未返回所查对象类型的实例列表")
            self.queried.setdefault(args["type"], {}).update({row["id"]: row for row in rows})
            self.visible_ids.update(row["id"] for row in rows)
            observation = {"objects": object_cards(rows), "count": len(rows)}
        else:
            target = args["object_id"]
            rows = result.get("objects") or []
            links = result.get("links") or []
            if any(target not in (link["source"], link["target"]) for link in links):
                raise RuntimeError("本体返回了与查询对象无关的链接")
            self.checked[target] = {"objects": rows, "links": links}
            self.visible_ids.update(row["id"] for row in rows)
            observation = {
                "objects": object_cards(rows),
                "relations": [{"type": link["type"], "source": link["source"], "target": link["target"]}
                              for link in links],
            }
        self.observations.append({"tool": name, "arguments": args, **observation})

    def model_observations(self):
        # Retain all selectable object IDs as earlier large tool results are compacted.
        observations = list(self.observations)
        used = 0
        for index in range(len(observations) - 1, 0, -1):
            observation = observations[index]
            used += len(json.dumps(observation, ensure_ascii=False))
            if used > 20000 and "objects" in observation:
                observations[index] = {"tool": observation["tool"], "arguments": observation["arguments"],
                                       "object_ids": [obj["id"] for obj in observation["objects"]]}
        return observations

    def selection(self, decision):
        if not self.queried:
            raise ValueError(f"先通过 {OBJECTS} 查询快照目录中的实际对象类型")
        # A model can reach a type through a relationship before it has
        # queried that type directly. Fetch its instances before finalizing.
        reached = {row["type"] for item in self.checked.values() for row in item["objects"]}
        kinds = selected_ids(decision.get("type"), set(self.queried) | (reached & self.types), "type") or list(self.queried)
        targets = selected_ids(decision.get("target"), self.visible_ids, "target")
        return kinds, targets

    def contract(self, kinds, targets):
        if any(key not in self.checked for key in targets):
            raise ValueError(f"交付前须对选中的对象实际调用 {RELATED}")
        inspected = targets or list(self.checked)
        # Keep a representative type and target for older consumers. The full scope is preserved separately.
        representative = next(((kind, key) for kind in kinds for key in inspected if key in self.queried[kind]), None)
        if representative is None:
            representative = next(((kind, key) for kind in kinds for key in inspected
                                   if any(row["id"] in self.queried[kind] for row in self.checked[key]["objects"])), None)
        if representative:
            kind, target = representative
        elif any(self.queried[kind] for kind in kinds):
            examples = [key for kind in kinds for key in self.queried[kind]][:4]
            action = {"calls": [{"tool": RELATED, "arguments": {"object_id": key}} for key in examples]}
            raise ValueError("请选择应核对的实际对象并查询关联，调用格式示例：" + json.dumps(action, ensure_ascii=False))
        else:
            if targets:
                raise ValueError("查询零条时 target 应为空")
            kind, target = kinds[0], ""
        rows = self.queried[kind]
        links = {link["id"]: link for result in self.checked.values() for link in result["links"]}
        related = {row["id"]: row for result in self.checked.values() for row in result["objects"]}
        return {
            "target": target or "", "type": kind, "count": len(rows), "models": self.models,
            "examples": list(rows.values())[:2], "links": list(links.values()),
            "related": {"objects": list(related.values()), "links": list(links.values())},
            "checked_ids": list(self.checked),
            "queried_counts": {kind: len(data) for kind, data in self.queried.items()},
        }


async def run_domain_expert(agent, requirement, business_rules, tool, gateway):
    tools = available_tools(agent)
    evidence = DomainEvidence(await tool(SNAPSHOT))
    empty = 0
    for turn in range(MAX_ROUNDS):
        system, user = expert_messages(agent, requirement, business_rules, tools, evidence.model_observations())
        # The model cannot infer these budgets from a tool schema. In particular
        # a scene with more than one page of objects used to repeat a rejected
        # batch until the whole run exhausted its turns.
        remaining = MAX_ROUNDS - turn
        capacity = MAX_TOOL_CALLS - len(evidence.executed)
        system += (f"\n本轮在内还剩 {remaining} 轮，最多再查询 {capacity} 次。"
                   f"每轮最多提交 {min(capacity, MAX_BATCH)} 项独立查询，先查对象，再用返回的 ID 查关联。"
                   "分批核验时只补充尚未执行的查询。达到需求的核对范围后立即提交 done，预留一轮完成。")
        if remaining == 1 or not capacity:
            system += "\n若已有足够证据，请现在提交 done，type 和 target 从已查对象及其关系中选择。"
        if not evidence.queried:
            user += "\n请用普通 JSON 正文提交查询清单，首轮只按类型查询对象。不要发出工具调用消息，也不要输出 XML 标记。"
        try:
            decision = await gateway.json(system, user, 2000)
        except EmptyCompletion:
            empty += 1
            if empty >= 3:
                raise ValueError("验收失败，领域专家连续收到空正文，未能提交有效的查询或结论") from None
            evidence.observations.append({"validation_error":"上次没有查询正文。请只在 JSON 的 calls 中列出查询，或查证后提交 done。"})
            continue
        empty = 0
        try:
            if not isinstance(decision, dict):
                raise ValueError("请以 JSON 对象提交 calls 或 done")
            finished = decision.get("done") is True
            if finished:
                kinds, targets = evidence.selection(decision)
                # Early completion names the objects the model chose. Obtain the missing evidence via MCP.
                actions = [{"tool": OBJECTS, "arguments": {"type": kind}}
                           for kind in kinds if kind not in evidence.queried]
                actions.extend({"tool": RELATED, "arguments": {"object_id": key}}
                               for key in targets if key not in evidence.checked)
                if not actions:
                    return evidence.contract(kinds, targets)
            else:
                actions = decision.get("calls")
                if not isinstance(actions, list) or not 1 <= len(actions) <= MAX_TOOL_CALLS:
                    raise ValueError(f"请选择 1 至 {MAX_BATCH} 项查询或提交 done")
            batch = [evidence.validate_call(action, tools) for action in actions]
            fresh = {}
            for name, args in batch:
                key = (name, json.dumps(args, ensure_ascii=False, sort_keys=True))
                if key not in evidence.executed:
                    fresh[key] = (name, args)
            if not fresh:
                raise ValueError("这些查询已经完成。若名称筛选没有命中，可去掉 q 按类型查询并从返回的对象 ID 中选择")
            if len(fresh) > capacity:
                raise ValueError("已达到本次核验的工具调用上限，请根据现有证据完成交付")
        except ValueError as exc:
            evidence.observations.append({"validation_error": str(exc)})
            continue
        # Remove stale paging advice only when a new read request succeeds.
        evidence.observations = [obs for obs in evidence.observations if "batch_notice" not in obs]
        # Validate the entire read-only request before executing any part of it.
        # Never infer the next page or silently claim its objects were checked.
        page = list(fresh.items())
        if not finished and len(page) > MAX_BATCH:
            evidence.observations.append({"batch_notice": f"仅执行前 {MAX_BATCH} 项新查询，后续未执行。",
                                          "unexecuted": [{"tool": n, "arguments": a} for _, (n, a) in page[MAX_BATCH:]]})
            page = page[:MAX_BATCH]
        for key, (name, args) in page:
            evidence.remember(name, args, await tool(name, **args))
            evidence.executed.add(key)
        if finished:
            try:
                return evidence.contract(kinds, targets)
            except ValueError as exc:
                evidence.observations.append({"validation_error": str(exc)})
    raise ValueError("验收失败，领域专家在查询轮数上限内未完成可核实的交付")
