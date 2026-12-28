"""Versioned OpenAI-compatible model connections for the workbench."""

import os
import sqlite3
import uuid
from pathlib import Path
from typing import Annotated, Literal
from urllib.parse import urlsplit

from cryptography.fernet import Fernet, InvalidToken
from pydantic import BaseModel, ConfigDict, Field, SecretStr, field_validator

from . import settings
from .store import dumps


class ModelInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=1, max_length=100)
    base_url: str = Field(min_length=1, max_length=2048)
    model_name: str = Field(min_length=1, max_length=200)
    temperature: float = Field(default=0.1, ge=0, le=2, allow_inf_nan=False)
    max_tokens: int = Field(default=32768, ge=1, le=131072)
    timeout_seconds: int = Field(default=600, ge=1, le=3600)
    thinking_mode: Literal["default", "disabled", "enabled"] = "default"
    api_key: SecretStr | None = None

    @field_validator("name", "model_name")
    @classmethod
    def nonblank(cls, value):
        if not value.strip():
            raise ValueError("请填写模型名称")
        return value.strip()

    @field_validator("base_url")
    @classmethod
    def valid_gateway(cls, value):
        value = value.strip().rstrip("/")
        parsed = urlsplit(value)
        if (parsed.scheme not in {"https", "http"} or not parsed.hostname or parsed.username is not None
                or parsed.password is not None or any(char in value for char in "\\?#")
                or any(char.isspace() or ord(char) < 32 for char in value)):
            raise ValueError("请使用 HTTP 或 HTTPS 网关地址，凭据请填写到 API Key 字段")
        # Force validation of the port without including the input in a response.
        try:
            _ = parsed.port
        except ValueError as exc:
            raise ValueError("无效的网关端口") from exc
        return value


class ModelUpdate(ModelInput):
    version: int = Field(ge=1)


class ModelConflict(ValueError):
    pass


class CredentialError(Exception):
    pass


RoutingID = Annotated[str, Field(min_length=1, max_length=256)]
RoutingMode = Literal["smart", "unified", "custom"]


class RoutingSettings(BaseModel, extra="forbid"):
    version: int = Field(ge=1)
    default_mode: RoutingMode
    unified_model: RoutingID | None
    chains: dict[RoutingID, Annotated[list[RoutingID], Field(min_length=1, max_length=4)]] = Field(max_length=256)
    default_backups: list[RoutingID] = Field(default_factory=list, max_length=4)
    custom: dict[RoutingID, RoutingID] = Field(max_length=256)


class ModelProfiles:
    category = "llm_profile"

    def __init__(self, store):
        self.store = store
        self.key_file = Path(store.path).parent / ".model-config.key"

    def _cipher(self, *, create):
        configured = os.environ.get("MODEL_CONFIG_ENCRYPTION_KEY")
        try:
            if configured:
                return Fernet(configured)
            if os.name == "nt":
                raise CredentialError("Windows 本地运行需要配置 MODEL_CONFIG_ENCRYPTION_KEY")
            import fcntl

            # Lock the key file before the first worker creates its key. Existing
            # encrypted records must always use the original installation key.
            flags = os.O_RDWR | os.O_NOFOLLOW | (os.O_CREAT if create else 0)
            with os.fdopen(os.open(self.key_file, flags, 0o600), "r+b") as stream:
                fcntl.flock(stream, fcntl.LOCK_EX)
                if os.fstat(stream.fileno()).st_mode & 0o077:
                    raise CredentialError("模型凭据文件权限需要设置为 0600")
                key = stream.read()
                if not key and create:
                    key = Fernet.generate_key()
                    stream.write(key)
                    stream.flush()
                    os.fsync(stream.fileno())
            return Fernet(key)
        except (OSError, ValueError) as exc:
            raise CredentialError("无法读取模型凭据加密密钥，请检查服务端配置") from exc

    def _encrypt(self, secret):
        return self._cipher(create=True).encrypt(secret.encode()).decode() if secret else ""

    def seed(self):
        # Bootstrap a new installation once. Existing workspaces own their model
        # IDs, encrypted keys and routing configuration, including prior versions.
        if self.store.record("llm_default", "active") is None:
            initial = ModelInput(name=settings.MODEL_NAME[:100], base_url=settings.MODEL_BASE_URL,
                                 model_name=settings.MODEL_NAME)
            self.store.seed_record(self.category, "default", {
                **initial.model_dump(exclude={"api_key"}), "id": "default",
                "sealed_key": self._encrypt(settings.MODEL_API_KEY),
            })
            self.store.seed_record("llm_default", "active", {"id": "default"})
        # Additional endpoints only receive tasks after explicit selection.
        self.store.seed_record("llm_routing", "active", {
            "default_mode": "smart", "unified_model": None, "chains": {}, "custom": {},
            "default_backups": [],
        })

    def _active_id(self):
        return self.store.record("llm_default", "active", 1)["id"]

    def _record(self, model_id, version=None):
        record = self.store.record(self.category, model_id, version)
        if record is None:
            raise KeyError("模型配置不存在")
        return record

    @staticmethod
    def _environment_key(record):
        gateway = os.getenv("MODEL_BASE_URL", "").strip().rstrip("/")
        if record.get("api_key_from_env") and gateway == record["base_url"]:
            return os.getenv("MODEL_API_KEY", "")
        return ""

    @staticmethod
    def _public(record, active_id):
        return {**{key: value for key, value in record.items() if key not in {"sealed_key", "api_key_from_env"}},
                "has_api_key": bool(record["sealed_key"] or ModelProfiles._environment_key(record)),
                "is_default": record["id"] == active_id}

    def list(self):
        active_id = self._active_id()
        profiles = [self._public(row, active_id) for row in self.store.records(self.category)]
        return sorted(profiles, key=lambda model: (not model["is_default"], model["name"], model["id"]))

    def ref(self, model_id, version=None):
        record = self._record(model_id, version)
        return {key: record[key] for key in ("id", "version", "name", "model_name")}

    def default_ref(self):
        return self.ref(self._active_id())

    def routing(self):
        return self.store.record("llm_routing", "active")

    def save_routing(self, body: RoutingSettings):
        ids = {m["id"] for m in self.store.records(self.category)}
        used = set(body.custom.values())
        if body.unified_model:
            used.add(body.unified_model)
        for chain in [*body.chains.values(), body.default_backups]:
            if len(set(chain)) != len(chain):
                raise ValueError("同一角色的首选模型和备用模型不能重复")
            used.update(chain)
        if not used <= ids:
            raise ValueError("所选模型不存在，请刷新后重试")
        try:
            return self.store.save_record("llm_routing", "active", body.model_dump(exclude={"version"}),
                                          expected_version=body.version)
        except ValueError as exc:
            raise ModelConflict(str(exc)) from exc

    def routing_refs(self, body, members):
        """Resolve once per run. Explicit bindings from older clients remain fixed."""
        if set(body.role_models) - members:
            raise ValueError("角色模型绑定包含团队外角色")
        if body.role_models and not body.model_strategy:
            return {"role_model_profiles": {r: self.ref(m) for r, m in body.role_models.items()}}
        settings = self.routing()
        if body.strategy_version is not None and body.strategy_version != settings["version"]:
            raise ValueError("模型调度策略已更新，请重新打开任务表单")
        mode = body.model_strategy or settings["default_mode"]
        config = {"role_model_policy": f"{mode}-v{settings['version']}"}
        if mode == "unified":
            model = body.unified_model or settings["unified_model"]
            if model:
                config["model_profile"] = self.ref(model)
            return config
        if mode == "custom":
            bindings = body.role_models if "role_models" in body.model_fields_set else settings["custom"]
            chains = {role: [model] for role, model in bindings.items()}
        else:
            chains = dict(settings["chains"])
            # Unassigned roles (including scene-specific agents) follow the current
            # default. Only configured IDs are eligible, never newly added endpoints.
            if order := settings.get("default_backups"):
                default = self._active_id()
                for role in members - chains.keys():
                    chains[role] = [default, *(m for m in order if m != default)][:4]
        refs = {role: [self.ref(model) for model in chain] for role, chain in chains.items() if role in members}
        if refs:
            config["role_model_profiles"] = {role: chain[0] for role, chain in refs.items()}
        backups = {role: chain[1:] for role, chain in refs.items() if len(chain) > 1}
        if backups:
            config["role_model_fallbacks"] = backups
        return config

    def resolve(self, model_id, version=None):
        record = self._record(model_id, version)
        sealed = record.pop("sealed_key")
        environment_key = self._environment_key(record)
        record.pop("api_key_from_env", None)
        try:
            return {**record, "api_key": self._cipher(create=False).decrypt(sealed.encode()).decode() if sealed else environment_key}
        except InvalidToken as exc:
            raise CredentialError("无法解密模型凭据，请恢复对应的服务端加密密钥") from exc

    def save(self, body, model_id=None):
        previous = self._record(model_id) if model_id is not None else {}
        model_id = model_id or ("model-" + uuid.uuid4().hex)
        version = previous.get("version", 0)
        if previous and version != body.version:
            raise ModelConflict("模型配置已有新版本，请刷新后编辑")
        sealed = previous.get("sealed_key", "")
        if body.api_key is not None:
            sealed = self._encrypt(body.api_key.get_secret_value())
        elif (sealed or self._environment_key(previous)) and body.base_url != previous["base_url"]:
            raise ValueError("更改网关地址时，请重新输入 API Key 或明确清空")
        record = {**body.model_dump(exclude={"api_key", "version"}), "id": model_id, "sealed_key": sealed}
        if previous.get("api_key_from_env") and body.api_key is None and body.base_url == previous["base_url"]:
            record["api_key_from_env"] = True
        # Versions are append-only. The primary key resolves concurrent edits
        # without overwriting the other writer's change.
        try:
            with self.store.db() as db:
                db.execute("INSERT INTO agent_records(category,id,version,content) VALUES(?,?,?,?)",
                           (self.category, model_id, version + 1, dumps(record)))
        except sqlite3.IntegrityError as exc:
            raise ModelConflict("模型配置已有新版本，请刷新后编辑") from exc
        return self._public({**record, "version": version + 1}, self._active_id())

    def set_default(self, model_id):
        record = self._record(model_id)
        with self.store.db() as db:
            db.execute("UPDATE agent_records SET content=? WHERE category='llm_default' AND id='active' AND version=1",
                       (dumps({"id": model_id}),))
        return self._public(record, model_id)
