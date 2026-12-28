import asyncio
from hashlib import sha256
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

from fastapi import FastAPI
import httpx
import pytest

from app import function_suggestions as module
from app.ontology_functions import function_display, publication_evidence


def test_standalone_function_display_exposes_only_visible_controls():
    fn = {"name": "追加条件", "version": 1, "content": "internal", "input_fields": [
        {"type": "object_list", "code": "sites", "label": "暂停办理"},
        {"type": "integer", "code": "limit", "label": "本轮限额"},
        {"type": "string", "code": "internal", "hidden": True}]}
    assert function_display(fn, {"sites": ["s1"], "limit": 0, "internal": "hidden"}, [{"id":"s1", "name":"体育馆"}]) == {
        "name": "追加条件", "version": 1, "inputs": [
            {"code":"sites", "label":"暂停办理", "value":"体育馆"},
            {"code":"limit", "label":"本轮限额", "value":0}]}


SOURCE = "def count_limit(snapshot: dict, arguments: dict) -> dict:\n    return {'result': {}}"
BODY = {"scene_id": "library", "scene_revision": "a" * 64, "code": "count_limit",
        "instruction": "检查最大借阅量", "input_fields": [{"code": "limit", "label": "限额", "type": "integer"}]}


@pytest.fixture
def api(monkeypatch):
    snapshot = {"scene": {"id": "library", "kind": "loan", "revision": BODY["scene_revision"],
                          "delivery": {"agents": [{"instructions": "private-context"}]}},
                "models": [{"objects": [{"id": "loan", "fields": [{"name": "books"}]}]}],
                "objects": [{"id": "private-row"}]}
    runtime = SimpleNamespace(get_snapshot=AsyncMock(return_value=snapshot))
    profiles = MagicMock()
    profiles.default_ref.return_value = dict(id="active", version=4, model_name="example")
    model = MagicMock()
    model.file = AsyncMock(return_value=SOURCE)
    provider = MagicMock()
    provider.return_value.__enter__.return_value = model
    monkeypatch.setattr(module, "ModelGateway", provider)
    check = AsyncMock(return_value=None)
    monkeypatch.setattr(module, "check_source", check)
    app = FastAPI()
    app.include_router(module.suggestion_routes(runtime, profiles))

    async def request(extra):
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
            return await client.post("/api/agent/functions/suggest", json={**BODY, **extra})
    return SimpleNamespace(ask=lambda **extra: asyncio.run(request(extra)), model=model,
                           check=check, profiles=profiles, runtime=runtime)


def test_suggest_uses_schema_only_and_corrects_against_language_check(api):
    api.check.side_effect = ["第 2 行，不支持 Import", None]
    api.model.file.side_effect = ["bad source", SOURCE]
    result = api.ask()
    assert result.status_code == 200
    assert result.json() == {"content": SOURCE, "model_name": "example"}
    api.profiles.resolve.assert_called_once_with("active", 4)
    first, second = [call.args[1] for call in api.model.file.await_args_list]
    assert "books" in first and "private" not in first
    assert "correction" not in json.loads(first)
    assert json.loads(second)["current_source"] == "bad source"
    assert "Import" in json.loads(second)["correction"]
    api.check.assert_awaited_with("count_limit", SOURCE)


@pytest.mark.parametrize("extra", [{"code": "not-ok"}, {"scene_id": "../admin"}, {"code": "def"},
                                  {"instruction": "  "}, {"publish": True}])
def test_suggest_invalid_request_does_not_call_model(api, extra):
    assert api.ask(**extra).status_code == 422
    api.runtime.get_snapshot.assert_not_called()
    api.model.file.assert_not_called()


def test_suggest_stale_scene_and_invalid_source(api):
    assert api.ask(scene_revision="f" * 64).status_code == 409
    api.model.file.assert_not_called()
    api.check.return_value = "语法错误"
    assert api.ask().status_code == 422
    assert api.model.file.await_count == 2


def test_suggestion_gateway_errors_are_sanitized(api):
    api.model.file.side_effect = ValueError("private gateway key or content")
    result = api.ask()
    assert result.status_code == 502 and "private" not in result.text


def test_only_bound_user_publication_enters_manifest():
    ref = {"code": "count_limit", "revision": "a" * 64}
    config = dict(validation={"function": ref}, scene_id="library", scene_kind="loan")
    definition = dict(**ref, scene_id="library", capability="loan", origin="user", status="published",
                      content=SOURCE, source_sha256=sha256(SOURCE.encode()).hexdigest(), version=1,
                      params=[], trials={"prepare": "private trial"}, credentials="sensitive")
    assert publication_evidence(config, {}) == {}
    evidence = publication_evidence(config, {"function_definition": definition})["function_definition"]
    assert "trials" not in evidence and "credentials" not in evidence
    assert evidence["params"] == [] and "base_function" not in evidence
    for patch in [{"scene_id": "other"}, {"content": "modified"}, {"status": "draft"}, {"revision": "b"*64}]:
        with pytest.raises(ValueError):
            publication_evidence(config, {"function_definition": {**definition, **patch}})
