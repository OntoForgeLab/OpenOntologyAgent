import json
import uuid
from typing import Any
from google.protobuf import json_format
from a2a import types

ROLE_NAMES={"product":"产品经理 Agent","domain":"领域 Agent","architect":"架构师 Agent","frontend":"前端开发专家 Agent","developer":"开发 Agent","tester":"测试 Agent"}

class A2ABus:
    def __init__(self,store,engine):self.store=store;self.engine=engine

    def card(self,role:str,base_url:str):
        value={
            "name":ROLE_NAMES[role],"description":f"OpenOntologyAgent的{ROLE_NAMES[role]}，使用版本化工件协作","version":"1.0.0",
            "supportedInterfaces":[{"url":f"{base_url}/a2a/{role}","protocolBinding":"JSONRPC","protocolVersion":"0.3"}],
            "capabilities":{"streaming":False,"pushNotifications":False},
            "defaultInputModes":["text"],"defaultOutputModes":["text","data"],
            "skills":[{"id":"software-engineering","name":"协作研发","description":"按角色契约处理研发任务","tags":["ontology","software","a2a"]}]
        }
        card=json_format.ParseDict(value,types.AgentCard())
        return json.loads(json_format.MessageToJson(card,preserving_proto_field_name=False))

    async def send(self,role:str,run_id:str,task_id:str,scene:dict,requirement:str,context:dict,extra:dict|None=None):
        message_dict={"messageId":uuid.uuid4().hex,"role":"ROLE_USER","parts":[{"text":json.dumps({"task_id":task_id,"run_id":run_id,"input_refs":list(context)},ensure_ascii=False)}],"metadata":{"runId":run_id,"taskId":task_id}}
        message=json_format.ParseDict(message_dict,types.Message())
        self.store.event(run_id,"a2a_message",role,{"task_id":task_id,"direction":"request","state":"TASK_STATE_SUBMITTED","message_id":message.message_id})
        self.store.event(run_id,"task_started",role,{"task_id":task_id})
        try:
            result=await self.engine.execute(role,run_id,scene,requirement,context,extra)
            task_dict={"id":task_id,"contextId":run_id,"status":{"state":"TASK_STATE_COMPLETED"},"metadata":{"runId":run_id,"agentId":role}}
            task=json_format.ParseDict(task_dict,types.Task())
            self.store.event(run_id,"a2a_message",role,{"task_id":task_id,"direction":"response","state":types.TaskState.Name(task.status.state),"result_keys":list(result)})
            self.store.event(run_id,"task_completed",role,{"task_id":task_id,"result_keys":list(result)})
            return result
        except Exception as exc:
            self.store.event(run_id,"a2a_message",role,{"task_id":task_id,"direction":"response","state":"TASK_STATE_FAILED","error":str(exc)})
            self.store.event(run_id,"task_failed",role,{"task_id":task_id,"error":str(exc)})
            raise

    async def handle_rpc(self,role:str,body:dict,run_context:dict[str,Any]):
        request_id=body.get("id")
        if body.get("method")!="message/send":
            return {"jsonrpc":"2.0","id":request_id,"error":{"code":-32601,"message":"only message/send is supported"}}
        params=body.get("params",{});metadata=params.get("message",{}).get("metadata",{})
        task_id=metadata.get("taskId") or metadata.get("task_id") or "external-"+uuid.uuid4().hex[:8]
        result=await self.send(role,run_context["run_id"],task_id,run_context["scene"],run_context["requirement"],run_context.get("context",{}))
        return {"jsonrpc":"2.0","id":request_id,"result":{"id":task_id,"contextId":run_context["run_id"],"status":{"state":"TASK_STATE_COMPLETED"},"artifacts":[{"name":"role-output","data":result}]}}
