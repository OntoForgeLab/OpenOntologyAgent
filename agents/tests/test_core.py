import asyncio
import json
import sys
from pathlib import Path
from types import SimpleNamespace
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from app import settings
from app.schemas import Plan
from app.model_gateway import ModelGateway,extract_json,parse_files
from app.store import Store
from app.a2a_bus import A2ABus
from app.delivery_contract import Registry

def valid_plan():
    return {"tasks":[{"task_id":"p","agent_id":"product","depends_on":[],"input_refs":[],"output_schema":"RequirementSpec"},{"task_id":"d","agent_id":"domain","depends_on":["p"],"input_refs":["RequirementSpec:v1"],"output_schema":"DomainContract"},{"task_id":"a","agent_id":"architect","depends_on":["d"],"input_refs":[],"output_schema":"ArchitectureSpec"},{"task_id":"fe","agent_id":"frontend","depends_on":["a"],"input_refs":[],"output_schema":"PageShell"},{"task_id":"dev","agent_id":"developer","depends_on":["a","fe"],"input_refs":[],"output_schema":"CodeChange"},{"task_id":"t","agent_id":"tester","depends_on":["dev"],"input_refs":[],"output_schema":"TestReport"}]}

def test_plan_and_cycle():
    Plan.model_validate(valid_plan()).validate_dag()
    value=valid_plan();value["tasks"][0]["depends_on"]=["t"]
    try:Plan.model_validate(value).validate_dag();assert False
    except ValueError:pass

def test_plan_replaces_duplicate_role():
    value=valid_plan();value["tasks"][1]["agent_id"]="product"
    try:Plan.model_validate(value).validate_dag();assert False
    except ValueError as exc:assert "exactly one" in str(exc)

def test_model_parsers():
    assert extract_json('```json\n{"ok":true}\n```')["ok"]
    files=parse_files('--- FILE: backend/domain.py ---\n```python\nx=1\n```\n--- FILE: frontend/src/Scenario.tsx ---\nexport default 1')
    assert files["backend/domain.py"]=="x=1\n"

def test_empty_reasoning_retries_with_larger_budget(monkeypatch):
    monkeypatch.setattr(settings,"MODEL_BASE_URL","http://localhost:19901/v1")
    gateway=ModelGateway()
    calls=[]
    responses=[
        SimpleNamespace(choices=[SimpleNamespace(finish_reason="length",message=SimpleNamespace(content=None,reasoning="thinking"))]),
        SimpleNamespace(choices=[SimpleNamespace(finish_reason="stop",message=SimpleNamespace(content='{"ok":true}',reasoning=""))]),
    ]
    def create(**kwargs):
        calls.append(kwargs)
        return responses[len(calls)-1]
    gateway.client=SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=create)))
    assert asyncio.run(gateway.complete("system","user",100))=='{"ok":true}'
    assert len(calls)==2 and calls[1]["max_tokens"]==16000
    assert "上一次仅产生了推理" in calls[1]["messages"][1]["content"]

def test_empty_stop_is_distinguished_from_plain_refusal(monkeypatch):
    import pytest
    from app.model_gateway import EmptyCompletion
    monkeypatch.setattr(settings,"MODEL_BASE_URL","http://localhost:19901/v1")
    with ModelGateway(exact_prompts=True) as gateway:
        message=SimpleNamespace(content="",reasoning=None,refusal=None)
        choice=SimpleNamespace(finish_reason="stop",message=message)
        monkeypatch.setattr(gateway,"_completion",lambda *_:SimpleNamespace(choices=[choice]))
        with pytest.raises(EmptyCompletion):
            asyncio.run(gateway.complete("system","user",100))
        message.refusal="refused"
        with pytest.raises(RuntimeError) as result:
            asyncio.run(gateway.complete("system","user",100))
        assert not isinstance(result.value,EmptyCompletion)


def test_developer_agent_has_documented_tools(tmp_path):
    registry = Registry(Store(tmp_path / "registry.db"))
    registry.seed()
    developer = next(agent for agent in registry.agents() if agent["id"] == "developer")
    assert developer["instructions"]
    assert "repo_apply_patch" in developer["tools"]
    assert "CodeChange" in developer["outputs"]

def test_single_file_accepts_plain_code_fence(monkeypatch):
    monkeypatch.setattr(settings,"MODEL_BASE_URL","http://localhost:19901/v1")
    gateway=ModelGateway()
    response=SimpleNamespace(choices=[SimpleNamespace(finish_reason="stop",message=SimpleNamespace(content='```python\nx=1\n```',reasoning=None))])
    gateway.client=SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=lambda **kwargs:response)))
    assert asyncio.run(gateway.file("system","user","backend/domain.py",100))=="x=1\n"

def test_truncated_source_retries_instead_of_accepting_unclosed_code_fence(monkeypatch):
    monkeypatch.setattr(settings,"MODEL_BASE_URL","http://localhost:19901/v1")
    gateway=ModelGateway()
    calls=[]
    responses=[
        SimpleNamespace(choices=[SimpleNamespace(finish_reason="length",message=SimpleNamespace(content='```python\nx=1\n',reasoning=None))]),
        SimpleNamespace(choices=[SimpleNamespace(finish_reason="stop",message=SimpleNamespace(content='```python\nx=1\n```',reasoning=None))]),
    ]
    def create(**kwargs):
        calls.append(kwargs)
        return responses[len(calls)-1]
    gateway.client=SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=create)))
    assert asyncio.run(gateway.file("system","user","backend/domain.py",100))=="x=1\n"
    assert [call["max_tokens"] for call in calls]==[100,16000]
    assert "上一次输出被截断" in calls[1]["messages"][1]["content"]


def test_repeated_truncation_is_an_error_not_a_partial_file(monkeypatch):
    import pytest
    from app.model_gateway import ModelError
    monkeypatch.setattr(settings,"MODEL_BASE_URL","http://localhost:19901/v1")
    gateway=ModelGateway()
    response=SimpleNamespace(choices=[SimpleNamespace(finish_reason="length",message=SimpleNamespace(content='{"partial":',reasoning=None))])
    gateway.client=SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=lambda **kwargs:response)))
    with pytest.raises(ModelError,match="未获得完整答复"):
        asyncio.run(gateway.file("system","user","backend/domain.py",100))

def test_store_and_agent_card(tmp_path):
    store=Store(tmp_path/"test.db");run=store.create_run("example","开发可回放的资料核对应用","rule")
    store.artifact(run,"RequirementSpec",{"summary":"test"},"product",["admin"],[])
    assert store.latest_artifact(run,"RequirementSpec")["content"]["summary"]=="test"
    bus=A2ABus(store,None);card=bus.card("product","http://localhost:8082")
    assert card["supportedInterfaces"][0]["protocolBinding"]=="JSONRPC"
    assert store.metrics(run)["agent_participation"]==1

def test_conflict_decision_is_validated(tmp_path):
    store=Store(tmp_path/"decision.db");run=store.create_run("example","开发可回放的资料核对应用","human")
    conflict=store.conflict(run,"选择规则",[{"title":"配置化"},{"id":"fixed","title":"代码内置"}])
    options=store.conflicts(run)[0]["options"]
    assert options[0]["id"]=="option-1"
    try:store.decide(run,conflict,{"option_id":"unknown","operator":"tester"});assert False
    except ValueError:pass
    store.decide(run,conflict,{"option_id":"fixed","operator":"api-smoke-test"})
    assert store.conflicts(run)[0]["status"]=="decided"
    try:store.decide(run,conflict,{"option_id":"fixed","operator":"api-smoke-test"});assert False
    except ValueError:pass
