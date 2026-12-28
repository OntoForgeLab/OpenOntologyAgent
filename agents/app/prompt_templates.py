"""Role-owned message templates. Only tokens in the template itself are expanded."""
import json
import re
from pathlib import Path


TEMPLATE_CATALOG = json.loads(Path(__file__).with_name("prompt_templates.json").read_text(encoding="utf-8"))
VARIABLE = re.compile(r"\{\{\s*([a-zA-Z_][a-zA-Z_0-9]*)\s*\}\}")


def effective_templates(outputs, overrides):
    return {key: overrides.get(key, spec["text"]) for key, spec in TEMPLATE_CATALOG.items()
            if spec["output"] in outputs}


def validate_templates(overrides):
    for key, value in overrides.items():
        spec = TEMPLATE_CATALOG.get(key)
        if spec is None:
            raise ValueError(f"无法识别提示词模板 {key}")
        if not value.strip() or len(value) > 32000:
            raise ValueError(f"{spec['name']}须为 1 至 32000 字")
        variables = set(VARIABLE.findall(value))
        unknown = variables.difference(spec["variables"])
        if unknown:
            raise ValueError(f"{spec['name']}使用了未知变量 {', '.join(sorted(unknown))}")


def role_template(agent, key):
    return (agent.get("prompt_templates") or {}).get(key, TEMPLATE_CATALOG[key]["text"])


def message_pair(agent, system_key, user_key, context):
    def substitute(match):
        value = context[match.group(1)]
        return value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)

    system = role_template(agent, system_key) + "\n" + agent["instructions"]
    return system, VARIABLE.sub(substitute, role_template(agent, user_key))


def developer_messages(agent, stage, requirement, business_rules, design, data_example, diagnostics=None, current_source=""):
    return message_pair(agent, "developer_system", stage, {
        "requirement": requirement, "business_rules": business_rules, "design": design,
        "data_example": data_example, "diagnostics": diagnostics, "current_source": current_source,
    })


def frontend_messages(agent, requirement, business_rules, design):
    return message_pair(agent, "frontend_system", "frontend_shell", {
        "requirement": requirement, "business_rules": business_rules, "design": design,
    })


def expert_messages(agent, requirement, business_rules, tool_catalog, observations):
    return message_pair(agent, "expert_system", "expert", {
        "requirement": requirement, "business_rules": business_rules,
        "tool_catalog": tool_catalog, "observations": observations,
    })
