from typing import Annotated, Any, Literal
from pydantic import BaseModel, Field, FiniteFloat, StringConstraints, field_validator, model_validator

Role = Literal["product", "domain", "architect", "frontend", "developer", "tester"]

TeamSource = Literal["scene", "saved", "custom", "recommended"]
Operator = Literal["local-user", "automated-test", "delegated"]
ObjectID = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=256)]
Assignments = Annotated[dict[ObjectID, ObjectID], Field(max_length=500)]
Condition = Annotated[str, Field(max_length=512)] | bool | int | FiniteFloat | Annotated[list[ObjectID], Field(max_length=500)] | Assignments
Reason = Annotated[str, StringConstraints(strip_whitespace=True, min_length=2, max_length=4000)]


class FunctionConditions(BaseModel):
    function_inputs: dict[Annotated[str, Field(pattern=r"^[A-Za-z][A-Za-z0-9_]{0,63}$")], Condition] = Field(default_factory=dict, max_length=32)

    @field_validator("function_inputs")
    @classmethod
    def check_function_inputs(cls, values):
        if {"operation", "proposal", "plans", "snapshot", "function", "revision", "function_ref"} & values.keys():
            raise ValueError("任务条件不能覆盖本体函数调用协议")
        return values


class Recalculation(FunctionConditions):
    rationale: Reason
    operator: Operator = "local-user"


class ConversationInput(BaseModel, extra="forbid"):
    mode: Literal["ask", "iterate"]
    message: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=4000)]
    request_id: str = Field(pattern=r"^[a-zA-Z0-9_-]{1,100}$")


class RunCreate(FunctionConditions):
    requirement: str = Field(min_length=8, max_length=12000)
    preview_prompts: bool = False
    shelter_drill: bool = False
    closed_site_id: str | None = Field(default=None, min_length=1, max_length=256)
    team_source: TeamSource | None = None
    discuss: bool = False
    decision_mode: Literal["human", "rule", "vote"] = "human"
    scene_revision: str | None = None
    team_id: str | None = None
    team_version: int | None = Field(default=None, ge=1)
    agent_ids: list[str] | None = Field(default=None, min_length=1, max_length=30)
    role_models: dict[ObjectID, ObjectID] = Field(default_factory=dict, max_length=30)

    model_strategy: Literal["smart", "unified", "custom"] | None = None
    strategy_version: int | None = Field(default=None, ge=1)
    unified_model: ObjectID | None = None

    @model_validator(mode="after")
    def validate_strategy(self):
        if self.role_models and self.model_strategy not in (None, "custom"):
            raise ValueError("仅自定义策略支持按角色绑定模型")
        if self.unified_model and self.model_strategy != "unified":
            raise ValueError("请使用统一模型策略")
        return self


class DecisionInput(BaseModel):
    option_id: str
    rationale: Reason
    assignments: Assignments | None = None
    operator: Operator = "local-user"


class AdjustmentPreview(BaseModel):
    option_id: ObjectID
    assignments: Assignments


class Artifact(BaseModel):
    run_id: str
    artifact_id: str
    version: int = 1
    producer: str
    visibility: list[str]
    source_refs: list[str] = []
    content: dict

class TaskNode(BaseModel):
    task_id: str
    agent_id: str
    depends_on: list[str] = []
    input_refs: list[str] = []
    output_schema: str | dict[str, Any]

class Plan(BaseModel):
    tasks: list[TaskNode]

    def validate_dag(self, team: set[str] | None = None) -> None:
        ids = [t.task_id for t in self.tasks]
        if len(ids) != len(set(ids)):
            raise ValueError("duplicate task_id")
        nodes = {t.task_id: t for t in self.tasks}
        for task in self.tasks:
            for dep in task.depends_on:
                if dep not in nodes:
                    raise ValueError(f"missing dependency {dep}")
        visiting: set[str] = set()
        visited: set[str] = set()
        def visit(node: str) -> None:
            if node in visiting: raise ValueError("DAG contains cycle")
            if node in visited: return
            visiting.add(node)
            for dep in nodes[node].depends_on: visit(dep)
            visiting.remove(node); visited.add(node)
        for node in nodes: visit(node)
        roles = [t.agent_id for t in self.tasks]
        if team is not None:
            unknown = set(roles) - team
            if unknown:
                raise ValueError(f"agents not in run team: {', '.join(sorted(unknown))}")
        elif len(roles) != 6 or set(roles) != {"product", "domain", "architect", "frontend", "developer", "tester"}:
            raise ValueError("plan must contain exactly one task for each of the six configured roles")
