"""Task-scoped failover between pinned, OpenAI-compatible model profiles."""

from .model_gateway import ModelError, ModelGateway
from .model_profiles import CredentialError


class RoleModelGateway:
    """Keep a successful replacement for every later call in the same task.

    Only transport, response-completeness and profile-resolution failures advance
    the chain. Schema and business acceptance errors stay with the caller.
    """

    def __init__(self, profiles, primary, fallbacks, *, recorder, execution=None):
        self.profiles = profiles
        self.refs = [primary, *fallbacks]
        self.recorder = recorder
        self.execution = execution if execution is not None else {}
        self.index = 0
        active = self.execution.get("model_profile")
        if active:
            self.index = next((i for i, ref in enumerate(self.refs)
                               if (ref["id"], ref["version"]) == (active["id"], active["version"])), 0)
        self.execution["model_profile"] = self.refs[self.index]

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return None

    @staticmethod
    def _reason(exc):
        if isinstance(exc, KeyError):
            return "模型配置不存在或绑定版本已失效"
        # ModelError and CredentialError messages are constructed locally and do
        # not contain response bodies, generated source or authentication headers.
        return str(exc) or type(exc).__name__

    async def _call(self, method, *args, **kwargs):
        last_error = None
        if previous := self.execution.pop("repair_from", None):
            self.recorder.model_fallback(previous, self.refs[self.index], "同一验收问题返工后仍存在")
        while self.index < len(self.refs):
            ref = self.refs[self.index]
            self.execution["model_profile"] = ref
            try:
                try:
                    profile = self.profiles.resolve(ref["id"], ref["version"])
                    gateway = ModelGateway(profile, exact_prompts=True)
                except (CredentialError, KeyError, ValueError) as exc:
                    raise ModelError(self._reason(exc)) from exc
                with gateway:
                    # The outer task binding supplies task/agent/attempt metadata.
                    # This nested binding ensures the wire trace names the profile
                    # that actually receives this request, including after failover.
                    with self.recorder.bind_profile(ref):
                        return await getattr(gateway, method)(*args, **kwargs)
            except ModelError as exc:
                last_error = exc
                if self.index + 1 >= len(self.refs):
                    break
                replacement = self.refs[self.index + 1]
                self.recorder.model_fallback(ref, replacement, self._reason(exc))
                self.index += 1
                self.execution["model_profile"] = replacement
        assert last_error is not None
        raise ModelError(f"主模型及备用模型均不可用；最后失败：{self._reason(last_error)}") from last_error

    async def complete(self, system, user, max_tokens=6000):
        return await self._call("complete", system, user, max_tokens)

    async def json(self, system, user, max_tokens=5000):
        return await self._call("json", system, user, max_tokens)

    async def file(self, system, user, path, max_tokens=14000):
        return await self._call("file", system, user, path, max_tokens)

    async def files(self, system, user, max_tokens=14000):
        return await self._call("files", system, user, max_tokens)
