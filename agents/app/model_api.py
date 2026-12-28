import time

import openai
from fastapi import APIRouter, HTTPException
from fastapi.exceptions import RequestValidationError
from fastapi.routing import APIRoute

from .model_gateway import ModelGateway
from .model_profiles import CredentialError, ModelConflict, ModelInput, ModelUpdate, RoutingSettings


class ModelRoute(APIRoute):
    def get_route_handler(self):
        handler = super().get_route_handler()

        async def handle(request):
            try:
                return await handler(request)
            except RequestValidationError as exc:
                # The default 422 includes the input, which can contain an API key.
                labels = {"name": "配置名称", "base_url": "网关地址", "model_name": "请求模型名",
                          "version": "版本", "temperature": "温度", "timeout_seconds": "超时",
                          "max_tokens": "输出上限", "api_key": "API Key", "thinking_mode": "思考模式"}
                fields = [labels.get(error["loc"][-1], "配置") for error in exc.errors()]
                raise HTTPException(422, "请检查" + "、".join(dict.fromkeys(fields))) from None
            except KeyError:
                raise HTTPException(404, "模型配置不存在") from None
            except ModelConflict as exc:
                raise HTTPException(409, str(exc)) from None
            except CredentialError as exc:
                raise HTTPException(503, str(exc)) from None
            except ValueError as exc:
                raise HTTPException(422, str(exc)) from None

        return handle


def model_routes(profiles):
    router = APIRouter(prefix="/api/agent/models", route_class=ModelRoute)

    @router.get("")
    def list_models():
        return profiles.list()

    @router.post("", status_code=201)
    def create_model(body: ModelInput):
        return profiles.save(body)

    @router.get("/routing")
    def routing():
        return profiles.routing()

    @router.put("/routing")
    def save_routing(body: RoutingSettings):
        return profiles.save_routing(body)

    @router.put("/{model_id}")
    def update_model(model_id: str, body: ModelUpdate):
        return profiles.save(body, model_id)

    @router.post("/{model_id}/default")
    def set_default(model_id: str):
        return profiles.set_default(model_id)

    @router.post("/{model_id}/test")
    async def test_connection(model_id: str):
        model = profiles.resolve(model_id)
        started = time.monotonic()
        try:
            await ModelGateway.probe(model)
        except openai.APIStatusError as exc:
            raise HTTPException(502, f"模型网关返回 HTTP {exc.status_code}，请核对地址、模型标识和凭据") from None
        except openai.APITimeoutError:
            raise HTTPException(502, "模型网关响应超时") from None
        except Exception:
            # Upstream exceptions and model responses can echo credentials.
            raise HTTPException(502, "未收到有效模型回复，请检查网关地址、模型标识与服务状态") from None
        return {"ok": True, "latency_ms": round((time.monotonic() - started) * 1000)}

    return router
