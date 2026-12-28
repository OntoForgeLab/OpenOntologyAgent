"""Strict import schemas. Field order and explicit empty values are part of the publication format."""
from typing import Any

from pydantic import BaseModel, ConfigDict, Field as attribute


def empty(value):
    return not value


def absent(value):
    return value is None


class Document(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)


class Field(Document):
    name: str = ""
    type: str = ""
    required: bool = False
    label: str = ""
    unit: str = attribute(default="", exclude_if=empty)


class ObjectType(Document):
    id: str = ""
    name: str = ""
    description: str = ""
    color: str = ""
    fields: list[Field] | None = None


class LinkType(Document):
    id: str = ""
    name: str = ""
    source: str = ""
    target: str = ""
    cardinality: str = ""
    source_field: str = attribute(default="", exclude_if=empty)
    target_field: str = attribute(default="", exclude_if=empty)


class Model(Document):
    summary: str = attribute(default="", exclude_if=empty)
    business_rules: str | None = attribute(default=None, exclude_if=absent)
    id: str = ""
    name: str = ""
    revision: str = ""
    objects: list[ObjectType] | None = None
    links: list[LinkType] | None = None


class Metric(Document):
    id: str = ""
    scene_id: str = attribute(default="", exclude_if=empty)
    name: str = ""
    kind: str = ""
    object_type: str = ""
    field: str = attribute(default="", exclude_if=empty)
    unit: str = ""
    group_link_type: str = attribute(default="", exclude_if=empty)
    filters: dict[str, Any] | None = attribute(default=None, exclude_if=empty)


class FunctionRef(Document):
    code: str = ""
    revision: str = ""


class Discussion(Document):
    topic: str = attribute(default="", exclude_if=empty)
    domain_focus: str = attribute(default="", exclude_if=empty)
    metric_focus: str = attribute(default="", exclude_if=empty)
    criteria: str = attribute(default="", exclude_if=empty)
    closed_site_id: str = attribute(default="", exclude_if=empty)
    function: FunctionRef | None = attribute(default=None, exclude_if=absent)


class Validation(Document):
    function: FunctionRef | None = None


class WorkspaceCase(Document):
    name: str = ""
    filters: dict[str, str] | None = attribute(default=None, exclude_if=empty)
    query: str = attribute(default="", exclude_if=empty)
    # Keep whole numbers as integers to preserve the canonical publication digest.
    minimum: int | float | None = attribute(default=None, exclude_if=absent)
    expected_ids: list[str] | None = None
    expected_totals: dict[str, int | float] | None = attribute(default=None, exclude_if=empty)


class Workspace(Document):
    title: str = ""
    description: str = attribute(default="", exclude_if=empty)
    object_type: str = ""
    columns: list[str] | None = None
    filters: list[str] | None = attribute(default=None, exclude_if=empty)
    minimum_field: str = attribute(default="", exclude_if=empty)
    group_by: str = attribute(default="", exclude_if=empty)
    sort_desc: str = attribute(default="", exclude_if=empty)
    totals: list[str] | None = attribute(default=None, exclude_if=empty)
    cases: list[WorkspaceCase] | None = None


class MatchConstraint(Document):
    name: str = ""
    demand: str = ""
    operator: str = ""
    supply: str = ""


class DispatchPolicy(Document):
    item: str = ""
    destination: str = ""
    unit: str = ""
    demand: str = ""
    capacity: str = ""
    priority: str = ""
    deadline: str = ""
    group: str = attribute(default="", exclude_if=empty)
    together: bool = False
    reserve: int = 0
    budget: int = 0
    fill: bool = False
    checks: list[MatchConstraint] | None = None


class AnalysisWalk(Document):
    name: str = ""
    start: str = ""
    path: list[str] | None = None


class ViewRole(Document):
    id: str = ""
    name: str = ""
    focus: str = ""
    questions: list[str] | None = None


class Experience(Document):
    walks: list[AnalysisWalk] | None = attribute(default=None, exclude_if=empty)
    theme: str = attribute(default="", exclude_if=empty)
    title: str = ""
    region: str = ""
    caption: str = ""
    water: list[list[int]] | None = attribute(default=None, exclude_if=empty)
    roles: list[ViewRole] | None = None


class Delivery(Document):
    capability: str = ""
    specialty: str = ""
    requirement: str = ""
    acceptance: list[str] | None = None
    team: dict[str, Any] | None = None
    agents: list[dict[str, Any]] | None = None
    discussion: Discussion | None = attribute(default=None, exclude_if=absent)
    validation: Validation | None = attribute(default=None, exclude_if=absent)
    workspace: Workspace | None = attribute(default=None, exclude_if=absent)
    dispatch: DispatchPolicy | None = attribute(default=None, exclude_if=absent)
    experience: Experience | None = attribute(default=None, exclude_if=absent)


class Scene(Document):
    delivery: Delivery | None = attribute(default=None, exclude_if=absent)
    id: str = ""
    kind: str = ""
    name: str = ""
    summary: str = ""
    business_rules: str | None = attribute(default=None, exclude_if=absent)
    business_rules_source: str = attribute(default="", exclude_if=empty)
    model_ids: list[str] | None = None
    data_snapshot: str = ""
    revision: str = attribute(default="", exclude_if=empty)
    metric_ids: list[str] | None = attribute(default=None, exclude_if=empty)
    team_id: str = attribute(default="", exclude_if=empty)
    template_id: str = attribute(default="", exclude_if=empty)
    template_revision: str = attribute(default="", exclude_if=empty)


class ObjectInstance(Document):
    id: str = ""
    scene_id: str = ""
    type: str = ""
    name: str = ""
    properties: dict[str, Any] | None = None
    visibility: list[str] | None = None


class LinkInstance(Document):
    id: str = ""
    scene_id: str = ""
    type: str = ""
    source: str = ""
    target: str = ""


class ModelRef(Document):
    id: str = ""
    revision: str = ""


class ModelDefinition(Model):
    metrics: list[Metric] | None = attribute(default=None, exclude_if=empty)


class ScenePackage(Document):
    upgrade_from: list[str] | None = attribute(default=None, exclude_if=empty)
    format_version: int = 0
    scene: Scene | None = None
    models: list[Model] | None = attribute(default=None, exclude_if=empty)
    model_refs: list[ModelRef] | None = attribute(default=None, exclude_if=empty)
    objects: list[ObjectInstance] | None = None
    links: list[LinkInstance] | None = None
    metrics: list[Metric] | None = attribute(default=None, exclude_if=empty)


class FunctionInput(Document):
    code: str = ""
    label: str = ""
    type: str = ""
    object_type: str = attribute(default="", exclude_if=empty)
    required: bool = False
    hidden: bool = attribute(default=False, exclude_if=empty)


class FunctionDependencies(Document):
    objects: dict[str, list[str]] | None = attribute(default=None, exclude_if=empty)
    links: dict[str, list[str]] | None = attribute(default=None, exclude_if=empty)


class FunctionDraft(Document):
    scene_id: str = ""
    version: int = 0
    name: str = ""
    description: str = ""
    content: str = ""
    input_fields: list[FunctionInput] | None = attribute(default=None, exclude_if=empty)
    dependencies: FunctionDependencies | None = attribute(default=None, exclude_if=absent)


class FunctionTrialRequest(Document):
    version: int = 0
    scene_revision: str = ""
    arguments: dict[str, Any] | None = None


class Query(Document):
    metric_id: str = ""
    revision: str = ""
    group_object_id: str = ""
    filters: dict[str, Any] | None = None
