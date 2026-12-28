"""Independent proposals and model review of a published scene's discussion topic."""
import json
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, StrictBool, ValidationError

from .planning import Text
from .prompt_templates import role_template

PROPOSALS = ("domain_plan", "metric_plan")
VOTES = ("product_vote", "source_vote", "test_vote")


class Offer(BaseModel):
    model_config = ConfigDict(extra="forbid")
    title: Text
    rationale: Text
    risk: Text


class IndependentOffer(Offer):
    objective: Text


class Placement(IndependentOffer):
    assignments: dict[str, str] = Field(max_length=500)


class ReferencedPlacement(IndependentOffer):
    assignment_ref: str = Field(min_length=1, max_length=64)


class Recommendation(BaseModel):
    model_config = ConfigDict(extra="forbid")
    preferred: Literal["domain_plan", "metric_plan"]
    reason: Text


class Assessment(Recommendation):
    conflict: StrictBool


def placement_changes(context, proposals):
    """Compare destinations from the pinned data, independently of proposal prose."""
    left, right = (proposals[key]["assignments"] for key in PROPOSALS)
    sites = context["sites"]

    def destination(site):
        return {"id": site, "name": sites[site].get("name", site)} if site else None

    return [
        {"id": key, "name": home["name"], "people": home["people"], "priority": home["priority"],
         "accessible": home["accessible"], "domain_plan": destination(left.get(key)),
         "metric_plan": destination(right.get(key))}
        for key, home in context["homes"].items() if left.get(key) != right.get(key)
    ]


def with_placement_changes(conflicts, context):
    if not context:
        return conflicts
    for conflict in conflicts:
        proposals = {option.get("id"): option for option in conflict["options"]}
        if all("assignments" in proposals.get(key, {}) for key in PROPOSALS):
            conflict["changes"] = placement_changes(context, proposals)
    return conflicts


async def discuss(gateway, agent, task, config, inputs, validate=None):
    topic = config.get("discussion") or {"topic": inputs["requirements"]["request"]}
    contract = config.get("function_contract") or {}
    context = config.get("placement")
    autonomous = config.get("discussion_version", 0) >= 3
    data = {"topic": topic["topic"], "rules": config["business_rules"],
            "request": inputs["requirements"]["request"], "criteria": topic.get("criteria") or "根据实际执行结果判断两份方案能否兼容，说明依据。",
            "acceptance": config["delivery"].get("acceptance")}
    if contract:
        data["verified_facts"] = contract["facts"]
        data["constraints"] = contract["instructions"]
        if task not in PROPOSALS and contract.get("review_instructions"):
            data["constraints"] = contract["review_instructions"]
    elif config.get("scope_counts"):
        data["verified_counts"] = config["scope_counts"]
    if task in PROPOSALS:
        if inputs.get("revision_request"):
            data["revision_request"] = inputs["revision_request"]
        template = "domain_offer" if task == "domain_plan" else "metric_offer"
        data["role"] = agent["name"]
        if not autonomous:
            data["focus"] = topic["domain_focus" if task == "domain_plan" else "metric_focus"]
        data["objects"] = {k: inputs["objects"].get(k) for k in ("type","count","examples","checked_ids")}
        measure = inputs["metrics"].get("verified_result") or {}
        data["measure"] = {k: measure.get(k) for k in ("name","value","unit")}
        schema = Placement if context or contract.get("mapping") else IndependentOffer if autonomous else Offer
        if context and not contract:
            data["placement"] = context
    else:
        template = "compare_offers" if task == "mediation" else task
        schema = Assessment if task == "mediation" else Recommendation
        data["proposals"] = {key: inputs[key] for key in PROPOSALS}
        if "comparison" in inputs:
            data["comparison"] = inputs["comparison"]
        if context:
            if not contract:
                data["placement"] = context
            data["changed_households"] = placement_changes(context, inputs)
            data["comparison_note"] = "changed_households 是逐户核对后的去向差异，null 表示等待。根据 criteria 判断这些差异是否需要裁决。"
    system = role_template(agent, template) + "\n" + agent["instructions"]
    choices = contract.get("mapping_choices") if schema is Placement else None
    if task in PROPOSALS:
        fields = {"objective": "依据自身专业职责和事实，自主选取本轮关注的目标",
                  "title": "方案名", "rationale": "结合证据说明选择和取舍", "risk": "未解决的风险"}
        if choices:
            data["mapping_choices"] = choices
            fields["assignment_ref"] = "mapping_choices 中符合自身目标的完整方案编号"
        elif schema is Placement:
            fields["assignments"] = {"对象ID": "去向ID"}
        if schema is Offer:
            fields.pop("objective")
        data["output_contract"] = fields
        system += "\n严格按 output_contract 返回 JSON。请自行形成观点，不需要刻意制造分歧。每段说明限制在 80 字内。"
        if autonomous:
            system += " 必须包含 objective、title、rationale、risk 四个字符串。先写 objective。"
            if choices:
                system += (" 选择覆盖目标的可行示例时，只返回 assignment_ref 引用整份方案，避免抄错。"
                           "若没有符合目标的示例，可用 assignments 对象代替 assignment_ref，提交自拟的完整分配。"
                           "二者只能有一个。四个文字字段只表达意图、取舍和风险，不写数字或编号。"
                           "示例只证明可行，不能证明排名。用“我倾向于保障…，愿意承担…”来解释，"
                           "禁止写‘最高、最低、最多、最少、最优、领先、排名第一、胜过、优于’。")
            elif schema is Placement:
                system += (" 另须提交 assignments 映射。编号只写在映射里。四个文字字段分别只写一句定性判断，"
                           "禁止写数字、编号、算式、统计或逐条推演。系统会另附本体核算明细。")
    elif contract.get("review_instructions"):
        # Trusted instructions from the versioned function take precedence over
        # presentation preferences in the role template. Model data stays in user.
        system += "\n评审输出必须遵守以下本体核验要求。\n" + contract["review_instructions"]
        system += "\nreason 仅写一句话，表达你认为应当如何权衡。不要引用具体事实明细，核验数据单独展示。"
    elif context:
        system += " 核对 verified 中的统计和名单差异，理由写具体取舍，禁止编造或颠倒大小关系。"
    for attempt in range(3):
        received = False
        try:
            raw = await gateway.json(system, json.dumps(data, ensure_ascii=False), 2400)
            received = True
            ref = None
            if choices and isinstance(raw, dict) and "assignment_ref" in raw:
                result = ReferencedPlacement.model_validate(raw).model_dump()
                ref = result.pop("assignment_ref")
                if ref not in choices:
                    raise ValueError("所引用的方案不在本轮可行示例中，请使用 mapping_choices 的键或自拟映射")
                # Expand exactly what the expert selected before sending it to
                # the same mandatory validation path used for a custom mapping.
                result["assignments"] = choices[ref]["assignments"]
            else:
                result = schema.model_validate(raw).model_dump()
            if contract or context or config.get("scope_counts"):
                if validate is None:
                    raise RuntimeError("缺少已绑定的本体函数核验器")
                if task in PROPOSALS or not (context or contract.get("mapping")) or contract.get("validate_review"):
                    checked = await validate(result)
                    if checked.get("violation"):
                        # Retries are separate model calls. Preserve only this
                        # expert's previous submission alongside the feedback.
                        if task in PROPOSALS:
                            if ref:
                                # A reference identifies the exact mapping. Repeating the invalid
                                # justification here made some models reproduce it verbatim.
                                data["previous_submission"] = {"assignment_ref": ref}
                            elif (schema is Placement and data.get("previous_submission") == result):
                                # Repeated prose can anchor the model to exactly the same invalid output.
                                # Keep the mapping available, with the full original in the audit events.
                                data["previous_submission"] = {"assignments": result["assignments"]}
                                system += "\n上次重复了未通过的答复。重新撰写全部文字，先核对核验反馈，再独立复核映射。"
                            else:
                                data["previous_submission"] = result
                        raise ValueError(checked["violation"])
                    if task in PROPOSALS:
                        derived = checked["result"]
                        if derived.keys() & result.keys():
                            raise RuntimeError("核验结果不能改写模型原始提案")
                        result.update(derived)
            if task in PROPOSALS:
                if ref:
                    result["assignment_ref"] = ref
                result.update(id=task, producer=agent["id"], proposer=agent["name"])
            if schema is Assessment and context:
                if not data["changed_households"] and result["conflict"]:
                    raise ValueError("两份逐户名单完全相同，不得仅因措辞差异要求人工裁决")
            if schema is Assessment and contract.get("mapping") and result["conflict"]:
                if inputs[PROPOSALS[0]]["assignments"] == inputs[PROPOSALS[1]]["assignments"]:
                    raise ValueError("两份分配完全相同，请复核分歧判断")
            return result
        except ValueError as exc:
            if isinstance(exc, ValidationError):
                error = str(exc.errors(include_input=False, include_url=False)[:3])
            elif str(exc).startswith("invalid model JSON"):
                error = "仅输出符合结构的 JSON"
            elif not received:
                raise
            else:
                error = str(exc)[:300]
            if attempt == 2:
                raise ValueError("验收失败，模型协商输出连续三次未通过校验：" + error) from exc
            data["validation_error"] = error
            if task not in PROPOSALS and contract.get("review_instructions"):
                system += "\n上次评审未通过。请重新措辞，严格按核验要求用一句简短的定性理由回答。"
            data["correction"] = "请依据核验意见修正原方案，完整返回指定 JSON。"
            if schema is Placement and "previous_submission" in data:
                data["correction"] = (
                    "previous_submission 未通过核验。先分清是文字还是映射违规。文字违规时只改写说明，去掉所有数字、编号和推演。"
                    "若 validation_error 有可行调整示例，请按目标独立选择一份完整映射，"
                    "或构造自己的可行方案。不得拼接不同样例或从旧稿补回未选的对象。核对约束后返回完整 JSON。"
                )
                if choices:
                    system += ("\n上次提案被核验拒绝。请先读 validation_error，重新写四句简短的定性文字。"
                               "若仅说明违规，保留选定的映射，只说希望保障什么及可能的代价，"
                               "不对结果进行排序。检查四个字段中没有‘最’字再返回。")
