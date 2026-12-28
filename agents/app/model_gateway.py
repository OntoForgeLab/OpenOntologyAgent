import asyncio
import json
import os
import re
from urllib.parse import urlsplit
from typing import Any
from openai import APITimeoutError, APIError, APIStatusError, DefaultHttpxClient, OpenAI, omit
from . import settings
from .prompt_trace import on_request, on_response


class ModelError(RuntimeError):
    """A gateway failure whose message is safe to show in the task timeline.

    Every message here is one we build ourselves. Upstream response bodies are
    never forwarded, because they can echo endpoint credentials or, for code
    tasks, the generated source itself.
    """


class EmptyCompletion(ModelError):
    """A successful completion ended with no usable message body."""


_QUERY = re.compile(r"(https?://[^\s?]+)\?\S*", re.I)
_SECRET = re.compile(r"\b(?:sk|ak|key|token|bearer)[-_A-Za-z0-9]{8,}\b", re.I)


def safe_detail(exc: Exception) -> str:
    """Keep enough of a transport error to debug it, without the credential."""
    text = " ".join(str(exc).split())[:160]
    return _SECRET.sub("***", _QUERY.sub(r"\1", text))


class ModelGateway:
    def __init__(self, profile=None, *, probe=False, exact_prompts=False):
        if profile is None:
            profile = {
                "base_url": settings.MODEL_BASE_URL, "api_key": settings.MODEL_API_KEY,
                "model_name": settings.MODEL_NAME, "temperature": 0.1,
                "max_tokens": 32768, "timeout_seconds": 600, "thinking_mode": "default",
            }
        if urlsplit(profile["base_url"]).hostname in {"gateway.example.invalid", "your-model-gateway"}:
            raise ValueError("未配置模型网关。请在模型管理中配置可用连接并设为默认，再发起新任务。离线案例无需连接。")
        self.model_name = profile["model_name"]
        self.exact_prompts = exact_prompts
        self.temperature = profile["temperature"]
        self.token_limit = profile["max_tokens"]
        self.thinking_mode = profile["thinking_mode"]
        timeout = profile["timeout_seconds"]
        if probe:
            timeout = min(timeout, 30)
        # The SDK also imports ambient headers. A configured endpoint gets only its own credential.
        headers = {line.split(":", 1)[0].strip(): omit
                   for line in os.getenv("OPENAI_CUSTOM_HEADERS", "").splitlines() if ":" in line}
        key = profile["api_key"]
        self.authenticated = bool(key)
        headers.update({"OpenAI-Organization": omit, "OpenAI-Project": omit,
                        "Authorization": f"Bearer {key}" if key else omit})
        self.client = OpenAI(base_url=profile["base_url"], api_key=key or "not-required",
                             http_client=DefaultHttpxClient(follow_redirects=False,
                                 event_hooks={"request":[on_request], "response":[record_response]}),
                             timeout=timeout, max_retries=0 if probe else 1, default_headers=headers)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.client.close()

    def _completion(self, system, user, budget):
        options = {}
        if not self.authenticated:
            options["extra_headers"] = {"Authorization": omit}
        if self.thinking_mode != "default":
            options["extra_body"] = {"chat_template_kwargs": {"enable_thinking": self.thinking_mode == "enabled"}}
        return self.client.chat.completions.create(
            model=self.model_name, messages=[{"role":"system","content":system}, {"role":"user","content":user}],
            temperature=self.temperature, max_tokens=budget, **options,
        )

    @classmethod
    async def probe(cls, profile):
        def call():
            with cls(profile, probe=True) as gateway:
                limit = gateway.token_limit or 32768
                budget = min(512, limit)
                for _ in range(2):
                    result = gateway._completion("Answer briefly.", "Reply OK.", budget)
                    choice = result.choices[0] if result.choices else None
                    if choice is None or choice.message is None:
                        raise ValueError("模型服务未返回对话响应")
                    if (choice.message.content or "").strip():
                        return
                    reasoning = (getattr(choice.message, "reasoning", None)
                                 or getattr(choice.message, "reasoning_content", None))
                    if choice.finish_reason != "length" and not reasoning:
                        raise ValueError("模型服务未返回最终答案")
                    budget = min(limit, max(budget * 2, 16000))
                raise ValueError("模型服务仅返回推理，未返回最终答案")
        # Keep transport/status exceptions intact for the management API's diagnostics.
        await asyncio.to_thread(call)

    async def complete(self, system: str, user: str, max_tokens: int = 6000) -> str:
        def call():
            limit = self.token_limit or 32768
            budget = min(max_tokens, limit)
            prompt = user
            truncated = False
            for attempt in range(2):
                try:
                    response = self._completion(system, prompt, budget)
                except APIStatusError as exc:
                    raise ModelError(f"模型服务返回 HTTP {exc.status_code}") from exc
                except APITimeoutError as exc:
                    raise ModelError("模型服务响应超时，请检查网关连通性或调高超时时间") from exc
                except APIError as exc:
                    raise ModelError(f"模型请求失败（{type(exc).__name__}）：{safe_detail(exc)}") from exc
                choices = getattr(response, "choices", None)
                choice = choices[0] if isinstance(choices, (list, tuple)) and choices else None
                if choice is None or getattr(choice, "message", None) is None:
                    break
                content = choice.message.content or ""
                if not isinstance(content, str):
                    raise ModelError("模型返回的正文格式错误")
                # finish_reason=length means that even a non-empty body may be only
                # the first half of a JSON document or source file. Never accept it
                # as a completed deliverable; retry within this profile's token cap.
                if content.strip() and choice.finish_reason != "length":
                    return content.strip()
                if getattr(choice.message, "refusal", None) or choice.finish_reason not in ("length", "stop"):
                    raise ModelError("模型未提供可用的文本答复")
                if choice.finish_reason != "length" and not getattr(choice.message, "reasoning", None):
                    raise EmptyCompletion("模型返回了空正文")
                truncated = choice.finish_reason == "length"
                budget = min(limit, max(budget * 2, 16000))
                if not self.exact_prompts:
                    prompt = user + ("\n上一次输出被截断。请重新给出完整最终交付，不要复述分析过程。"
                                     if content.strip() else
                                     "\n上一次仅产生了推理而没有最终内容。请直接给出要求的最终交付，不要复述分析过程。")
            if truncated:
                raise ModelError("模型输出达到 token 上限，未获得完整答复")
            if choice is not None and choice.message is not None:
                raise EmptyCompletion("模型返回了空正文")
            raise ModelError("模型未返回有效的回答文本")
        return await asyncio.to_thread(call)

    async def json(self, system: str, user: str, max_tokens: int = 5000) -> dict[str, Any]:
        last = ""
        if not self.exact_prompts:
            system += "\n只输出一个合法 JSON 对象，不要 Markdown，不要解释。"
        for _ in range(2):
            text = await self.complete(system, user, max_tokens)
            last = text
            try:
                return extract_json(text)
            except Exception:
                if not self.exact_prompts:
                    user += "\n上一次输出不是合法 JSON，请重新输出完整 JSON。"
        # Truncation is the common cause, and the size is the one clue that is always
        # safe to log: the body itself may embed the requirement or generated source.
        raise ModelError(f"模型未返回完整 JSON（{len(last)} 字符），可能被输出上限截断")

    async def files(self, system: str, user: str, max_tokens: int = 14000) -> dict[str, str]:
        text = await self.complete(system + "\n使用 --- FILE: 相对路径 --- 标记逐个输出完整文件，不要省略代码。", user, max_tokens)
        files = parse_files(text)
        if not files: raise ValueError(f"no files in model response: {text[:500]}")
        return files

    async def file(self, system: str, user: str, path: str, max_tokens: int = 14000) -> str:
        text = await self.complete(system + "\n只输出指定文件的完整源码，不要解释。", user, max_tokens)
        marked = parse_files(text)
        if marked:
            if set(marked) != {path}:
                raise ValueError(f"model returned unexpected files: {sorted(marked)}")
            return marked[path]
        fenced = re.search(r"```(?:python|tsx|typescript|ts)?\s*\n(.*?)```", text, re.S)
        content = fenced.group(1) if fenced else text
        # A truncated response may contain the opening fence without its closing
        # mate. Never persist Markdown as Python/TypeScript source.
        content = re.sub(r"^\s*```(?:python|tsx|typescript|ts)?\s*\n", "", content)
        content = re.sub(r"\n```\s*$", "", content)
        if not content.strip():
            raise ValueError(f"empty source file: {path}")
        return content.strip() + "\n"

def record_response(response):
    on_response(response, extract_json)


def extract_json(text: str) -> dict[str, Any]:
    text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text.strip())
    try:
        value = json.loads(text)
        if isinstance(value, dict): return value
    except json.JSONDecodeError:
        pass
    decoder = json.JSONDecoder()
    for i, char in enumerate(text):
        if char != "{": continue
        try:
            value, _ = decoder.raw_decode(text[i:])
            if isinstance(value, dict): return value
        except json.JSONDecodeError:
            continue
    raise ValueError("no JSON object")

def parse_files(text: str) -> dict[str, str]:
    pattern = re.compile(r"---\s*FILE:\s*([^\n-]+?)\s*---\s*\n(.*?)(?=\n---\s*FILE:|\Z)", re.S)
    files: dict[str, str] = {}
    for path, content in pattern.findall(text):
        path = path.strip().replace("\\", "/")
        if path.startswith("/") or ".." in path.split("/"):
            raise ValueError(f"unsafe generated path: {path}")
        content = content.strip()
        if content.startswith("```"):
            content = re.sub(r"^```[^\n]*\n", "", content)
            content = re.sub(r"\n```$", "", content)
        files[path] = content + "\n"
    return files
