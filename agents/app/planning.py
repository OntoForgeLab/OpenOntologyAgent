"""Constrained, role-owned decisions. Only projected fields are sent to the model."""
import json

from pydantic import BaseModel, ConfigDict, Field, StrictBool, StringConstraints, ValidationError
from typing import Annotated

from .prompt_templates import role_template
from .case_charts import chart_prompt, compile_charts

Text = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=600)]
Items = Annotated[list[Text], Field(min_length=1, max_length=8)]


class Breakdown(BaseModel):
    model_config = ConfigDict(extra="forbid")
    tasks: Items
    acceptance: Items
    source_first: StrictBool
    review: StrictBool
    reason: Text


class Design(BaseModel):
    design: Text
    interactions: Items


class Review(BaseModel):
    checks: Items
    risks: Items


async def structured(gateway, agent, template, data, schema, *, axes=None):
    system = role_template(agent, template) + "\n" + agent["instructions"]
    if axes:
        system += ("\n本次架构设计还需编排专题分析。最终格式为 JSON 对象，包含 design、interactions 和 charts。"
                   "根据用户需求，选择最有解释力的不同维度与指标。每项格式为 "
                   '{"axis":"维度编号","measure":"这个维度下的指标编号","style":"bars","sort":"desc"}。'
                   "style 可选 bars（横条）、columns（柱形）、dots（点图）。sort 选 asc（值升序）或 desc（值降序）。"
                   "只引用 chart_catalog 中的维度和对应指标的键。若按状态分组，优先分析总需求量，避免重复限定同一状态。")
        data = {**data, "chart_catalog": chart_prompt(axes), "charts_required": min(len(axes), 2)}
        system += f" charts 数组须有 {data['charts_required']} 项。"
    prompt = json.dumps(data, ensure_ascii=False)
    for attempt in range(3):
        try:
            result = await gateway.json(system, prompt, 2400)
            output = schema.model_validate(result).model_dump()
            if axes:
                try:
                    compile_charts(axes, result.get("charts"))
                    if set(result) != {"design", "interactions", "charts"}:
                        raise ValueError("只返回 design、interactions、charts")
                except ValueError as err:
                    if attempt == 2:
                        raise ValueError("专题分析配置未通过核验，" + str(err)) from err
                    prompt = json.dumps({**data,"validation_error":str(err)},ensure_ascii=False)
                    continue
                output["charts"] = result["charts"]
            return output
        except ValueError as exc:
            if isinstance(exc, ValidationError):
                errors = exc.errors(include_input=False, include_url=False)[:3]
            elif str(exc).startswith("invalid model JSON"):
                errors = ["仅返回完整合法的 JSON 对象，精简内容，不要附加解释。"]
            else:
                raise
            if attempt == 2:
                raise ValueError("验收失败，模型未按约定返回结构化产物") from exc
            prompt = json.dumps({**data, "validation_error": errors}, ensure_ascii=False)
