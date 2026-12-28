"""Task dependencies shared by run planning and the Agent directory."""

TASK_CONTRACT = (
    ("requirements", "RequirementSpec", (), ("requirement",)),
    ("sources", "SourceEvidence", (), ("requirement",)),
    ("objects", "DomainContract", (), ("requirement",)),
    ("metrics", "MetricContract", ("objects",), ("objects",)),
    ("design", "ArchitectureSpec", ("requirements","sources","objects","metrics"), ("requirement","requirements","sources","objects","metrics")),
    ("shell", "PageShell", ("design",), ("requirement","design","previous_diagnostics")),
    ("implementation", "CodeChange", ("design","shell"), ("requirement","design","previous_diagnostics")),
    ("quality", "TestReport", ("implementation",), ("implementation",)),
)

TASK_LABELS = {
    "requirements": "拆解产品需求",
    "sources": "核验公开来源",
    "objects": "读取本体对象与关系",
    "metrics": "沿关系验算指标",
    "design": "设计业务视图与证据下钻",
    "shell": "设计页面骨架与视觉",
    "implementation": "开发应用交互",
    "quality": "构建应用并验证业务交互",
}

EXECUTION = {
    "requirements": "模型拆解功能和验收条件，决定来源核验顺序及是否加评审",
    "sources": "MCP 来源检索",
    "objects": "模型根据角色指令选择本体查询工具与核对对象",
    "metrics": "MCP 指标查询",
    "design": "模型结合已核验数据和裁决设计交互",
    "shell": "模型生成 HTML 外壳与样式，平台内嵌交互脚本",
    "implementation": "模型生成代码",
    "quality": "应用构建与浏览器测试",
}


def work_steps(capabilities):
    outputs = {task: output for task, output, _, _ in TASK_CONTRACT}
    return [
        {
            "task_id": task,
            "name": TASK_LABELS[task],
            "execution": EXECUTION[task],
            "input_refs": [outputs.get(ref, ref) for ref in inputs],
            "output": output,
            "next_tasks": [TASK_LABELS[other] for other, _, deps, _ in TASK_CONTRACT if task in deps],
        }
        for task, output, _, inputs in TASK_CONTRACT if output in capabilities
    ]


def adapt_plan(base, agents, constraint, spec=None, *, discussion=False, voting=False, single_offer=False):
    """Only trusted task contracts can extend the plan. A model never assigns permissions."""
    from copy import deepcopy
    from .schemas import Plan

    tasks = deepcopy(base["tasks"])
    nodes = {task["task_id"]: task for task in tasks}

    def link(target, source):
        nodes[target]["depends_on"].append(source)
        nodes[target]["input_refs"].append(source)

    def insert(task_id, name, owner, schema, inputs, target):
        task = {"task_id": task_id, "name": name, "agent_id": nodes[owner]["agent_id"],
                "depends_on": list(inputs), "input_refs": list(inputs), "output_schema": schema}
        tasks.insert(tasks.index(nodes[target]), task)
        nodes[task_id] = task
        link(target, task_id)

    link("objects", "requirements")
    link("sources", "requirements")
    if spec and spec["source_first"]:
        link("objects", "sources")
    if discussion:
        inputs = ["requirements", "objects", "metrics"]
        insert("domain_plan", "领域专家独立提案", "objects", "ExpertOffer", inputs, "design")
        insert("metric_plan", "指标专家独立提案", "metrics", "ExpertOffer", inputs, "design")
        compare = ["requirements", "domain_plan", "metric_plan"]
        insert("mediation", "评估方案分歧", "design", "OfferAssessment", compare, "design")
        if voting:
            for voter, name, owner in (("product_vote", "产品表决", "requirements"),
                                       ("source_vote", "来源表决", "sources"), ("test_vote", "测试表决", "quality")):
                insert(voter, name, owner, "OfferVote", [*compare,"mediation"], "design")
    elif single_offer:
        insert("domain_plan", "生成可核验方案", "objects", "ExpertOffer", ["requirements", "objects", "metrics"], "design")
    elif constraint:
        insert("priority", "按登记优先级试排", "objects", "ShelterProposal", ["metrics"], "design")
        insert("small", "按家庭人数试排", "metrics", "ShelterProposal", ["metrics"], "design")
    if spec and spec["review"]:
        insert("review", "核对方案与验收条件", "quality", "DesignReview", ["requirements", "design"], "implementation")
    plan = {"tasks": tasks}
    Plan.model_validate(plan).validate_dag({agent["id"] for agent in agents})
    return plan
