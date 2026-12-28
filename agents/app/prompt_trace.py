"""Capture the SDK's serialized model request at the HTTP boundary."""

from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from hashlib import sha256
import json
import time
from threading import Event, RLock
from uuid import uuid4


_active = ContextVar("model_request_trace", default=None)


def on_request(request):
    trace = _active.get()
    if trace is not None:
        recorder, run_id, actor, context, preview = trace
        recorder.dispatch(request, run_id, actor, context, preview)


def on_response(response, parse_content=None):
    trace = _active.get()
    request_id = response.request.extensions.get("prompt_request_id")
    if trace is not None and request_id:
        recorder, run_id, actor, context, _ = trace
        payload = {**context, "request_id": request_id, "http_status": response.status_code}
        if start := response.request.extensions.get("model_started"):
            payload["duration_ms"] = round((time.monotonic() - start) * 1000)
        if response.status_code == 200 and parse_content:
            # Non-streaming requests only. Hash the JSON projection at the wire
            # boundary; never persist raw responses, reasoning, or HTTP headers.
            try:
                body = json.loads(response.read())
                usage = body.get("usage") or {}
                payload["usage"] = {key:usage[key] for key in ("prompt_tokens","completion_tokens","total_tokens")
                                    if type(usage.get(key)) is int and usage[key] >= 0}
                if context.get("output_schema") in ("ExpertOffer", "OfferAssessment", "OfferVote", "ArchitectureSpec"):
                    content = parse_content(body["choices"][0]["message"]["content"])
                    normalized = {k: v.strip() if isinstance(v, str) else v for k, v in content.items()}
                    if context.get("output_schema") == "ArchitectureSpec" and isinstance(normalized.get("interactions"), list):
                        normalized["interactions"] = [v.strip() if isinstance(v, str) else v for v in normalized["interactions"]]
                    canonical = json.dumps(normalized, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
                    payload["result_sha256"] = sha256(canonical.encode()).hexdigest()
            except (ValueError, TypeError, KeyError, IndexError, AttributeError):
                pass  # The gateway handles malformed responses and retries.
        recorder.store.event(run_id, "model_response", actor, payload)


@dataclass
class PendingRequest:
    run_id: str
    ready: Event = field(default_factory=Event)
    approved: bool = False


class PromptRecorder:
    def __init__(self, store):
        self.store = store
        self.pending = {}
        self.lock = RLock()
        self.closed = False

    @contextmanager
    def bind(self, run_id, config, task, agent, attempt):
        context = {
            "task_id": task["task_id"], "attempt": attempt,
            "output_schema": task.get("output_schema"),
            "agent_version": agent.get("version"), "scene_revision": config.get("scene_revision"),
            "model_profile": config.get("model_profile"),
        }
        token = _active.set((self, run_id, agent["id"], context, config.get("preview_prompts", False)))
        try:
            yield
        finally:
            _active.reset(token)

    @contextmanager
    def bind_profile(self, model_profile):
        """Temporarily name the actual profile inside an existing task trace."""
        trace = _active.get()
        if trace is None:
            yield
            return
        recorder, run_id, actor, context, preview = trace
        token = _active.set((recorder, run_id, actor, {**context, "model_profile":model_profile}, preview))
        try:
            yield
        finally:
            _active.reset(token)

    def model_fallback(self, previous, replacement, reason):
        """Audit a switch without recording prompts, responses or credentials."""
        trace = _active.get()
        if trace is None:
            return
        _, run_id, actor, context, _ = trace
        self.store.event(run_id, "model_fallback", actor, {
            "task_id":context["task_id"], "attempt":context["attempt"],
            "from_model":previous, "to_model":replacement, "reason":reason,
        })

    def dispatch(self, request, run_id, actor, context, preview):
        request_id = uuid4().hex
        payload = {**context, "request_id": request_id, "body": json.loads(request.content)}
        # Capture only the JSON submitted for inference. Authentication is in the headers.
        if preview:
            pending = PendingRequest(run_id)
            with self.lock:
                if self.closed or self.store.run_status(run_id) != "running":
                    raise RuntimeError("运行已暂停")
                self.store.event(run_id, "model_request_preview", actor, payload)
                self.pending[request_id] = pending
            try:
                pending.ready.wait()
                if not pending.approved:
                    raise RuntimeError("本次模型请求已取消")
            finally:
                with self.lock:
                    self.pending.pop(request_id, None)
        request.extensions["prompt_request_id"] = request_id
        request.extensions["model_started"] = time.monotonic()
        self.store.event(run_id, "model_request", actor, payload)

    def pending_ids(self, run_id):
        with self.lock:
            return [key for key, item in self.pending.items() if item.run_id == run_id and not item.ready.is_set()]

    def approve(self, run_id, request_id):
        with self.lock:
            pending = self.pending.get(request_id)
            if not pending or pending.run_id != run_id or pending.ready.is_set() or self.store.run_status(run_id) != "running":
                raise ValueError("请求已处理或已过期，请刷新")
            self.store.event(run_id, "model_request_approved", "local-user", {"request_id": request_id})
            pending.approved = True
            pending.ready.set()

    def cancel(self, run_id=None):
        with self.lock:
            if run_id is None:
                self.closed = True
            for pending in self.pending.values():
                if run_id is None or pending.run_id == run_id:
                    pending.ready.set()
