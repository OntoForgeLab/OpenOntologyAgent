import asyncio
import os
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import AsyncMock

import httpx
from cryptography.fernet import Fernet
from fastapi import FastAPI
import pytest

from app import settings
from app.model_api import model_routes
from app.model_gateway import ModelGateway
from app.model_profiles import ModelConflict, ModelInput, ModelProfiles, ModelUpdate
from app.store import Store, dumps


@pytest.fixture
def profiles(tmp_path, monkeypatch):
    if os.name == "nt":
        monkeypatch.setenv("MODEL_CONFIG_ENCRYPTION_KEY", Fernet.generate_key().decode())
    else:
        monkeypatch.delenv("MODEL_CONFIG_ENCRYPTION_KEY", raising=False)
    monkeypatch.setattr(settings, "MODEL_BASE_URL", "http://localhost:19901/v1")
    monkeypatch.setattr(settings, "MODEL_NAME", "gateway-alias")
    monkeypatch.setattr(settings, "MODEL_API_KEY", "test-gateway-only")
    result = ModelProfiles(Store(tmp_path / "profiles.db"))
    result.seed()
    return result


def model(**kwargs):
    return {"name": "实验网关", "base_url": "http://localhost:19902/v1", "model_name": "lab-chat", **kwargs}


def test_only_configured_gateway_is_seeded(profiles):
    profile, = profiles.list()
    assert profile["id"] == profiles.default_ref()["id"] == "default"
    assert profile["base_url"] == "http://localhost:19901/v1"
    assert profile["name"] == profile["model_name"] == "gateway-alias"
    assert profile["thinking_mode"] == "default"
    assert profiles.routing()["chains"] == {}
    assert profiles.routing()["default_backups"] == []


def test_default_routing_encrypted_credentials_and_history(profiles, monkeypatch):
    original = profiles.default_ref()
    assert original == {"id": "default", "name": "gateway-alias", "model_name": "gateway-alias", "version": 1}
    assert profiles.list()[0]["has_api_key"] is True
    new = profiles.save(ModelInput(**model(api_key="test-lab-only")))
    profiles.set_default(new["id"])
    edited = profiles.save(ModelUpdate(**model(name="业务开发", version=1)), new["id"])
    assert edited["version"] == 2 and edited["is_default"]
    assert profiles.resolve(new["id"], 1)["name"] == "实验网关"
    assert profiles.resolve(new["id"], 2)["api_key"] == "test-lab-only"
    stored = profiles.store.path.read_bytes()
    assert b"test-gateway-only" not in stored and b"test-lab-only" not in stored
    if os.name == "nt":
        assert not profiles.key_file.exists()
    else:
        assert profiles.key_file.stat().st_mode & 0o777 == 0o600
    assert not {"sealed_key", "api_key"}.intersection(edited)
    # Restart uses persisted profiles and the original key file.
    monkeypatch.setattr(settings, "MODEL_NAME", "changed-env-alias")
    again = ModelProfiles(Store(profiles.store.path))
    again.seed()
    assert again.default_ref()["id"] == new["id"]
    assert again.resolve("default", 1)["model_name"] == "gateway-alias"
    assert again.resolve("default", 1)["api_key"] == "test-gateway-only"


def test_address_updates_require_explicit_secret_and_fresh_version(profiles):
    saved = profiles.save(ModelInput(**model(api_key="test-private-key")))
    model_id = saved["id"]
    override = model(base_url="http://localhost:19902/other/v1", version=1)
    with pytest.raises(ValueError, match="重新输入"):
        profiles.save(ModelUpdate(**override), model_id)
    cleared = profiles.save(ModelUpdate(**override, api_key=""), model_id)
    assert not cleared["has_api_key"] and not profiles.resolve(model_id)["api_key"]
    assert profiles.resolve(model_id, 1)["api_key"] == "test-private-key"
    with pytest.raises(ModelConflict):
        profiles.save(ModelUpdate(**override), model_id)


def test_portable_key_is_used_only_for_the_configured_gateway(profiles, monkeypatch):
    record = profiles.store.record("llm_profile", "default")
    record.pop("version")
    record.update(sealed_key="", api_key_from_env=True)
    with profiles.store.db() as db:
        db.execute("UPDATE agent_records SET content=? WHERE category='llm_profile' AND id='default' AND version=1",
                   (dumps(record),))

    monkeypatch.setenv("MODEL_API_KEY", "portable-test-key")
    monkeypatch.setenv("MODEL_BASE_URL", "http://localhost:19902/v1")
    assert not profiles.resolve("default")["api_key"]
    monkeypatch.setenv("MODEL_BASE_URL", record["base_url"] + "/")
    assert profiles.resolve("default")["api_key"] == "portable-test-key"
    public = profiles.list()[0]
    assert public["has_api_key"] and "api_key_from_env" not in public

    change = dict(name="gateway-alias", base_url=record["base_url"], model_name=record["model_name"])
    profiles.save(ModelUpdate(**change, version=1), "default")
    assert profiles.resolve("default")["api_key"] == "portable-test-key"
    profiles.save(ModelUpdate(**change, version=2, api_key=""), "default")
    assert not profiles.resolve("default")["api_key"]


def test_two_concurrent_edits_have_one_winner(profiles):
    def edit(name):
        try:
            return profiles.save(ModelUpdate(name=name, base_url=settings.MODEL_BASE_URL,
                                            model_name="model", version=1), "default")["version"]
        except ModelConflict:
            return "conflict"

    with ThreadPoolExecutor(2) as workers:
        outcomes = list(workers.map(edit, ("甲", "乙")))
    assert set(outcomes) == {2, "conflict"}


def test_management_api_never_echoes_credentials(profiles, monkeypatch):
    app = FastAPI()
    app.include_router(model_routes(profiles))
    failing = AsyncMock(side_effect=RuntimeError("bad gateway test-gateway-only test-form-private"))
    monkeypatch.setattr(ModelGateway, "probe", failing, raising=False)

    async def exercise():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
            res = await client.post("/api/agent/models", json=model(api_key="test-form-private"))
            assert res.status_code == 201, res.status_code
            obj = res.json()
            assert obj["has_api_key"] and not obj["is_default"] and "test-form-private" not in res.text
            base = "/api/agent/models/" + obj["id"]
            assert (await client.post(base + "/default")).json()["is_default"] is True
            bad = await client.post(base + "/test")
            assert bad.status_code == 502 and "test-form-private" not in bad.text
            failing.assert_awaited_once()
            assert failing.await_args.args[0]["api_key"] == "test-form-private"
            good = AsyncMock(return_value=None)
            monkeypatch.setattr(ModelGateway, "probe", good)
            result = await client.post(base + "/test")
            assert result.json()["ok"] is True and result.json()["latency_ms"] >= 0
            response = await client.get("/api/agent/models")
            assert sum(row["is_default"] for row in response.json()) == 1
            assert "test-form-private" not in response.text and "sealed_key" not in response.text
            invalid = await client.post("/api/agent/models", json=model(base_url="https://host/v1?token=test-form-private", api_key="test-form-private"))
            assert invalid.status_code == 422 and "test-form-private" not in invalid.text
            invalid = await client.post("/api/agent/models", json=["test-form-private"])
            assert invalid.status_code == 422 and "test-form-private" not in invalid.text
            assert (await client.post("/api/agent/models/missing/default")).status_code == 404
    asyncio.run(exercise())


def test_routing_api_validates_chains_and_preserves_versioned_defaults(profiles):
    app = FastAPI()
    app.include_router(model_routes(profiles))
    url = "/api/agent/models/routing"

    async def exercise():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
            initial = (await client.get(url)).json()
            assert initial["version"] == 1 and initial["default_mode"] == "smart"
            for patch in [{"chains":{"product":["default","default"]}}, {"chains":{"product":[]}},
                          {"custom":{"developer":"unknown"}}, {"unified_model":"missing"}]:
                assert (await client.put(url, json={**initial, **patch})).status_code == 422
            backup = profiles.save(ModelInput(**model()))["id"]
            changed = {**initial, "default_mode":"unified", "unified_model":backup,
                       "custom":{"product":"default"}, "chains":{"tester":["default",backup]}}
            saved = await client.put(url, json=changed)
            assert saved.status_code == 200 and saved.json() == {**changed, "version":2}
            assert (await client.put(url, json=initial)).status_code == 409
            restarted = ModelProfiles(Store(profiles.store.path))
            restarted.seed()
            assert restarted.routing() == saved.json()
            assert "sealed_key" not in saved.text and "api_key" not in saved.text

    asyncio.run(exercise())
