from typing import Annotated

from pydantic import BaseModel, Field, StringConstraints

from .delivery_tasks import work_steps
from .schemas import TeamSource
from .prompt_templates import effective_templates, validate_templates

Identifier = Annotated[str, StringConstraints(pattern=r"^[a-z][a-z0-9-]{1,63}$")]
# Capabilities are application contracts. Many scenes may bind the same contract.
CAPABILITIES = {
    "supply-impact": ("产业链影响分析", "supply-expert"),
    "shelter-allocation": ("应急安置调配", "shelter-expert"),
    "service-recovery": ("公共服务恢复评估", "recovery-expert"),
}


def capability(scene):
    value = (scene.get("delivery") or {}).get("capability") or scene.get("kind")
    spec = scene.get("delivery") or {}
    if value not in CAPABILITIES and not (value and (spec.get("workspace") or spec.get("dispatch"))):
        raise ValueError(f"场景使用尚未注册的业务能力 {value}")
    return value

TOOLS = {
    "ontology_get_snapshot": "读取指定场景和版本的公开对象、关系、指标及来源",
    "ontology_query_objects": "按类型查对象实例",
    "ontology_get_related": "查对象关联和明细",
    "ontology_query_metrics": "读取已定义指标及关联明细",
    "docs_search": "检索本场景登记的官方资料与原文定位",
    "repo_read": "读取本次受控工作区的网页源码或测试契约",
    "repo_apply_patch": "写入本次工作区的静态网页脚本",
    "repo_apply_tests": "写入本次工作区的验收说明",
    "tests_run": "执行可信的静态网页业务与浏览器测试",
    "build_preview": "构建可离线打开的网页并发布预览",
}

REQUIRED_TOOLS = {
    "RequirementSpec": set(),
    "SourceEvidence": {"docs_search"},
    "DomainContract": {"ontology_get_snapshot", "ontology_query_objects", "ontology_get_related"},
    "MetricContract": {"ontology_query_metrics"},
    "ArchitectureSpec": set(),
    "PageShell": {"repo_read", "repo_apply_patch"},
    "CodeChange": {"repo_read", "repo_apply_patch"},
    "TestReport": {"repo_read", "repo_apply_tests", "tests_run", "build_preview"},
}

BUILTIN_AGENTS = [
    ("product", "产品经理", "把需求整理成明确可验证的目标。", ["docs_search"], ["RequirementSpec"], []),
    ("source-review", "来源核验", "核对资料地址、日期、原文定位与证据完整性。", ["docs_search"], ["SourceEvidence"], []),
    ("metrics", "指标建模专家", "核对对象的计量粒度，保留指标值和支持明细。", ["ontology_query_metrics"], ["MetricContract"], []),
    ("architect", "软件架构师", "按业务需求组织静态页面视图、筛选、下钻和测试契约。", [], ["ArchitectureSpec"], []),
    ("frontend", "前端开发专家", "按需求设计页面骨架与视觉系统，用 CSS 实现布局，脚本由平台内嵌，保证断网可用。", ["repo_read", "repo_apply_patch"], ["PageShell"], []),
    ("developer", "开发工程师", "在既定外壳内用浏览器原生 JavaScript 实现静态页面。", ["repo_read", "repo_apply_patch"], ["CodeChange"], []),
    ("tester", "测试工程师", "独立核对业务数据、浏览器交互和离线构建。", ["repo_read", "repo_apply_tests", "tests_run", "build_preview"], ["TestReport"], []),
    ("supply-expert", "产业链专家", "沿原材料、下游产品和企业关系核查可能受到影响的企业。", list(REQUIRED_TOOLS["DomainContract"]), ["DomainContract"], ["supply-impact"]),
    ("shelter-expert", "安置协调专家", "核对家庭同行、无障碍需求、可选安置点和剩余容量。", list(REQUIRED_TOOLS["DomainContract"]), ["DomainContract"], ["shelter-allocation"]),
    ("recovery-expert", "公共服务恢复专家", "按日期评估服务、设施和临时替代安排，记录观察范围和来源。", list(REQUIRED_TOOLS["DomainContract"]), ["DomainContract"], ["service-recovery"]),
]

BASE_MEMBERS = ["product", "architect", "frontend", "developer", "tester"]


class AgentInput(BaseModel):
    id: Identifier | None = None
    name: str = Field(min_length=1, max_length=80)
    instructions: str = Field(min_length=1, max_length=4000)
    tools: list[str] = Field(default_factory=list, max_length=len(TOOLS))
    outputs: list[str] = Field(min_length=1, max_length=len(REQUIRED_TOOLS) + 1)
    specialties: list[str] = Field(default_factory=list, max_length=20)
    prompt_templates: dict[str, str] | None = None
    version: int | None = Field(default=None, ge=1)


class TeamInput(BaseModel):
    id: Identifier | None = None
    name: str = Field(min_length=1, max_length=80)
    agent_ids: list[Identifier] = Field(min_length=1, max_length=30)
    version: int | None = Field(default=None, ge=1)


class RecommendationInput(BaseModel):
    team_source: TeamSource | None = None
    requirement: str = Field(min_length=8, max_length=12000)
    scene_revision: str | None = None
    team_id: str | None = None
    team_version: int | None = Field(default=None, ge=1)
    agent_ids: list[Identifier] | None = Field(default=None, min_length=1, max_length=30)


def describe_agent(agent):
    specialist = bool({"DomainContract", "MetricContract", "SourceEvidence"}.intersection(agent["outputs"]))
    capabilities = [output for output in agent["outputs"] if supports_output(agent, output)]
    templates = effective_templates(agent["outputs"], agent.get("prompt_templates") or {})
    return {**agent, "prompt_templates": templates, "role_group": "specialist" if specialist else "engineering", "capabilities": capabilities, "work_steps": work_steps(capabilities),
            "agent_card": f"/a2a/{agent['id']}/.well-known/agent-card.json"}


def supports_output(agent, output):
    return output in agent["outputs"] and output in REQUIRED_TOOLS and REQUIRED_TOOLS[output].issubset(agent["tools"])


class Registry:
    def __init__(self, store):
        self.store = store

    def seed(self):
        for id_, name, instructions, tools, outputs, specialties in BUILTIN_AGENTS:
            self.store.seed_record("agent", id_, {
                "id": id_, "name": name, "instructions": instructions, "tools": sorted(tools),
                "outputs": outputs, "specialties": specialties, "preset": True,
            })
        self.seed_team("team-base", "基础研发团队", "base", BASE_MEMBERS)
        for scene, (name, expert) in CAPABILITIES.items():
            self.seed_team(f"team-{scene}", name + "团队", "scenario",
                           [*BASE_MEMBERS, expert, "metrics", "source-review"])

    def seed_team(self, id_, name, kind, agent_ids):
        """Preset teams gain newly registered engineering roles once; edited teams and frozen runs stay untouched."""
        old = self.store.record("team", id_)
        if old is None:
            self.store.seed_record("team", id_, {"id": id_, "name": name, "kind": kind, "agent_ids": agent_ids})
            return
        if old.get("version") == 1 and set(agent_ids) - set(old.get("agent_ids") or []):
            body = {key: value for key, value in old.items() if key != "version"}
            self.store.save_record("team", id_, {**body, "agent_ids": agent_ids})

    def agents(self):
        active = {row[0] for row in BUILTIN_AGENTS}
        return [describe_agent(agent) for agent in self.store.records("agent")
                if not agent.get("preset") or agent["id"] in active or agent["version"] > 1]

    def teams(self):
        active = {f"team-{key}" for key in CAPABILITIES}
        return [team for team in self.store.records("team")
                if team.get("kind") != "scenario" or team["id"] in active or team["version"] > 1]

    def save_agent(self, id_, body, create):
        old = self.store.record("agent", id_)
        if not (id_ or body.id) or (not create and not old):
            raise KeyError("agent ID is required and must exist for update")
        if body.id and id_ and body.id != id_:
            raise ValueError("agent ID cannot be changed")
        if set(body.tools) - TOOLS.keys():
            raise ValueError("unknown tool")
        if set(body.outputs) - REQUIRED_TOOLS.keys():
            raise ValueError("unknown output type")
        templates = body.prompt_templates if body.prompt_templates is not None else (old or {}).get("prompt_templates", {})
        validate_templates(templates)
        value = body.model_dump(exclude={"version"})
        value["prompt_templates"] = templates
        value.update(id=id_ or body.id, preset=bool(old and old.get("preset")))
        return describe_agent(self.store.save_record("agent", value["id"], value, create=create,
                                                      expected_version=body.version if not create else None))

    def save_team(self, id_, body, create):
        old = self.store.record("team", id_) if id_ else None
        if not (id_ or body.id) or (not create and not old):
            raise KeyError("team ID is required and must exist for update")
        if body.id and id_ and body.id != id_:
            raise ValueError("team ID cannot be changed")
        self.members(body.agent_ids)
        value = {**body.model_dump(exclude={"version"}), "id": id_ or body.id, "kind": (old or {}).get("kind", "custom")}
        return self.store.save_record("team", value["id"], value, create=create,
                                      expected_version=body.version if not create else None)

    def scene_agents(self, scene):
        agents = {agent["id"]: agent for agent in self.agents()}
        for record in (scene.get("delivery") or {}).get("agents") or []:
            definition = AgentInput.model_validate(record)
            if not definition.id or set(definition.tools) - TOOLS.keys() or set(definition.outputs) - REQUIRED_TOOLS.keys():
                raise ValueError("场景包含无效的 Agent 定义")
            validate_templates(definition.prompt_templates or {})
            agents[definition.id] = describe_agent({
                **definition.model_dump(), "version": definition.version or 1, "preset": bool(record.get("preset")),
            })
        return list(agents.values())

    @staticmethod
    def _baseline(ids, pool):
        """A published scene package predates any role added to the platform after it.

        The baseline engineering roles are platform guarantees, not scene data, so a
        scene whose baked-in team still lists only the older members gains the newer
        baseline role instead of silently losing that stage of the delivery. New roles
        sit next to their baseline neighbours so the scene's own member order survives.
        """
        known = {agent["id"] for agent in pool}
        order = list(ids)
        for position, role in enumerate(BASE_MEMBERS):
            if role not in known or role in order:
                continue
            anchor = next((earlier for earlier in reversed(BASE_MEMBERS[:position]) if earlier in order), None)
            order.insert(0 if anchor is None else order.index(anchor) + 1, role)
        return order

    def resolve_team(self, scene, team_id=None, version=None, agent_ids=None, source=None):
        if source in {"scene", "recommended"} and (team_id or version or agent_ids):
            raise ValueError("当前团队来源不能同时指定团队或成员")
        if source == "saved" and not team_id:
            raise ValueError("请指定团队库中的团队")
        if source == "custom" and not agent_ids:
            raise ValueError("请选择成员")
        if version and not team_id:
            raise ValueError("团队版本需要指定团队")
        if team_id and agent_ids:
            raise ValueError("请选择已保存团队或自选成员")
        pool = self.scene_agents(scene)
        if source == "recommended":
            return None, pool
        if agent_ids:
            return {"name": "本次自选团队"}, self.members(agent_ids, pool)
        embedded = (scene.get("delivery") or {}).get("team") or {}
        default = scene.get("team_id") or scene.get("default_team_id") or embedded.get("id")
        if not team_id and not version and embedded.get("agent_ids") and default == embedded.get("id"):
            return ({k:v for k,v in embedded.items() if k != "agents"},
                    self.members(self._baseline(embedded["agent_ids"], pool), pool))
        team_id = team_id or default
        if not team_id:
            return None, pool
        team = self.store.record("team", team_id, version)
        if not team:
            raise KeyError("团队不存在")
        # Explicitly selected saved teams use the configured global roles.
        return team, self.members(team["agent_ids"])

    def members(self, ids, candidates=None):
        if len(ids) != len(set(ids)):
            raise ValueError("成员中有重复的 Agent")
        agents = {agent["id"]: agent for agent in (self.agents() if candidates is None else candidates)}
        unknown = set(ids) - agents.keys()
        if unknown:
            raise ValueError(f"未找到 Agent: {', '.join(sorted(unknown))}")
        return [agents[id_] for id_ in ids]

    def recommend(self, scene_kind, requirement, candidates=None):
        source = self.agents() if candidates is None else candidates
        suggested = {}
        missing = []
        for output in REQUIRED_TOOLS:
            capable = [agent for agent in source if supports_output(agent, output)]
            if not capable:
                missing.append(output)
                continue
            def score(agent):
                specialties = agent["specialties"]
                return (
                    int(scene_kind in specialties),
                    sum(1 for term in specialties if term.casefold() in requirement.casefold()),
                    int(not agent.get("preset")),
                    agent["id"],
                )
            selected = max(capable, key=score)
            reason = "领域与场景匹配" if scene_kind in selected["specialties"] else "工具与预计产物匹配"
            member = suggested.setdefault(selected["id"], {"agent_id":selected["id"], "name":selected["name"], "reason":reason, "deliverables":[]})
            member["deliverables"].append(output)
        return {
            "advisor": "SA 解决方案架构师",
            "members": [{**a, "deliverable":"、".join(a["deliverables"])} for a in suggested.values()],
            "missing_capabilities": missing,
        }
