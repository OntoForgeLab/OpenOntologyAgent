import json
import os
import sqlite3
import threading
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from . import settings

def now(): return datetime.now(timezone.utc).isoformat()
def dumps(value): return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


class ConversationConflict(Exception):
    pass


class Store:
    def __init__(self, path: Path | None = None):
        self.path = Path(path or os.getenv("WORKBENCH_DB") or settings.RUNS / "workbench.db")
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.lock = threading.RLock()
        with self.db() as db:
            db.execute("PRAGMA journal_mode=WAL")
            db.executescript(Path(__file__).with_name("schema.sql").read_text(encoding="utf-8"))

    @contextmanager
    def db(self):
        connection = sqlite3.connect(self.path, timeout=30)
        connection.row_factory = sqlite3.Row
        try:
            yield connection
            connection.commit()
        except BaseException:
            connection.rollback()
            raise
        finally:
            connection.close()

    def create_run(self, scene_id: str, requirement: str, decision_mode: str, config=None, *, iteration=None) -> str:
        run_id = "run-" + uuid.uuid4().hex[:12]; timestamp=now()
        with self.lock, self.db() as db:
            db.execute("INSERT INTO runs VALUES(?,?,?,?,?,?,?,?,?,?,?)",(run_id,scene_id,requirement,"queued",decision_mode,"{}",None,None,None,timestamp,timestamp))
            if config is not None:
                db.execute("INSERT INTO agent_records VALUES(?,?,?,?)",("run_config",run_id,1,dumps(config)))
            # Atomically link exactly one child, even if a client retries a lost response.
            if iteration:
                self._insert_turn(db, config["parent_run_id"], **iteration, child_run_id=run_id)
        (settings.RUNS/run_id/"workspace").mkdir(parents=True,exist_ok=True)
        (settings.RUNS/run_id/"artifacts").mkdir(parents=True,exist_ok=True)
        (settings.RUNS/run_id/"replay").mkdir(parents=True,exist_ok=True)
        self.event(run_id,"run_created","platform",{"scene_id":scene_id,"decision_mode":decision_mode})
        return run_id

    def import_worker_bundle(self, bundle):
        """Materialize an authenticated coordinator snapshot in a worker-local DB.

        The worker never opens the coordinator database. Retried assignments keep
        the existing local copy and must not execute a second worker.
        """
        run = bundle["run"]
        run_id = run["id"]
        config = bundle["config"]
        with self.lock, self.db() as db:
            exists = db.execute("SELECT id FROM runs WHERE id=?", (run_id,)).fetchone()
            if exists:
                row = db.execute("SELECT content FROM agent_records WHERE category='run_config' AND id=? AND version=1",
                                 (run_id,)).fetchone()
                if not row or json.loads(row["content"]) != config:
                    raise ValueError("工作端已有不同的同名任务")
                return False
            db.execute("INSERT INTO runs VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                       (run_id,run["scene_id"],run["requirement"],run["status"],run["decision_mode"],
                        dumps(run["plan"]),run.get("source_revision"),run.get("demo_url"),run.get("error"),
                        run["created_at"],run["updated_at"]))
            db.execute("INSERT INTO agent_records VALUES('run_config',?,1,?)",(run_id,dumps(config)))
            for state in run.get("task_states", []):
                content = {k:v for k,v in state.items() if k != "version"}
                db.execute("INSERT INTO agent_records VALUES(?,?,?,?)",
                           ("tasks:"+run_id,state["task_id"],state["version"],dumps(content)))
            for event in bundle.get("events", []):
                db.execute("INSERT INTO events VALUES(?,?,?,?,?,?)",
                           (run_id,event["seq"],event["type"],event["actor"],dumps(event["payload"]),event["created_at"]))
            for artifact in bundle.get("artifacts", []):
                db.execute("INSERT INTO artifacts VALUES(?,?,?,?,?,?,?,?)",
                           (run_id,artifact["artifact_id"],artifact["version"],artifact["producer"],
                            dumps(artifact["visibility"]),dumps(artifact["source_refs"]),dumps(artifact["content"]),
                            artifact["created_at"]))
            for conflict in bundle.get("conflicts", []):
                db.execute("INSERT INTO conflicts VALUES(?,?,?,?,?,?,?)",
                           (conflict["id"],run_id,conflict["title"],dumps(conflict["options"]),conflict["status"],
                            dumps(conflict["decision"]) if conflict.get("decision") else None,conflict["created_at"]))
        (settings.RUNS/run_id/"replay").mkdir(parents=True,exist_ok=True)
        return True

    @staticmethod
    def _insert_turn(db, run_id, *, status, turn, child_run_id=None):
        row = db.execute("SELECT status FROM runs WHERE id=?", (run_id,)).fetchone()
        if not row or row["status"] != status:
            raise ConversationConflict("任务状态已变化，请刷新后重试")
        try:
            db.execute("""INSERT INTO conversation_turns
                (run_id,request_id,mode,message,answer,source,created_at,child_run_id)
                VALUES(?,?,?,?,?,?,?,?)""", (run_id, turn["request_id"], turn["mode"], turn["message"],
                                            turn["answer"], turn["source"], now(), child_run_id))
        except sqlite3.IntegrityError as exc:
            raise ConversationConflict("消息已处理，请刷新对话") from exc

    def save_answer(self, run_id, status, turn):
        with self.lock, self.db() as db:
            db.execute("BEGIN IMMEDIATE")
            self._insert_turn(db, run_id, status=status, turn=turn)

    def conversation(self, run_id, *, request_id=None, limit=-1):
        sql = """SELECT request_id,mode,message,answer,source,created_at,child_run_id
                 FROM conversation_turns WHERE run_id=?"""
        args = [run_id]
        if request_id is not None:
            sql += " AND request_id=?"
            args.append(request_id)
        with self.db() as db:
            rows = db.execute(sql + " ORDER BY created_at DESC LIMIT ?", (*args, limit)).fetchall()
        return [{k:v for k,v in dict(row).items() if v is not None} for row in reversed(rows)]

    def update_run(self, run_id: str, **fields):
        if not fields:return
        fields["updated_at"]=now(); keys=list(fields)
        with self.lock,self.db() as db: db.execute(f"UPDATE runs SET {','.join(k+'=?' for k in keys)} WHERE id=?",(*[dumps(fields[k]) if isinstance(fields[k],(dict,list)) else fields[k] for k in keys],run_id))
    def run_status(self, run_id):
        with self.db() as db:
            row = db.execute("SELECT status FROM runs WHERE id=?", (run_id,)).fetchone()
        if not row:
            raise KeyError(run_id)
        return row["status"]

    def get_run(self, run_id: str) -> dict[str,Any]:
        with self.db() as db:
            row = db.execute("""SELECT r.*, (SELECT MAX(created_at) FROM conversation_turns
                              WHERE run_id=r.id) AS last_message_at FROM runs r WHERE id=?""", (run_id,)).fetchone()
        if not row: raise KeyError(run_id)
        result=dict(row)
        for key in ("plan",):
            try:result[key]=json.loads(result[key])
            except Exception:result[key]={}
        result["metrics"]=self.metrics(run_id)
        if config := self.record("run_config",run_id):
            result.update({key: config[key] for key in ("scene_revision", "team_snapshot")})
            result.update({key: config[key] for key in ("team_source", "function_inputs", "validation",
                           "business_rules_source", "parent_run_id", "discuss", "iteration") if key in config})
            if profile := config.get("model_profile"):
                result["model_profile"] = {key: profile[key] for key in ("id", "version", "name", "model_name")}
            if profiles := config.get("role_model_profiles"):
                result["role_model_profiles"] = {
                    role:{key:profile[key] for key in ("id", "version", "name", "model_name")}
                    for role, profile in profiles.items()
                }
            if fallbacks := config.get("role_model_fallbacks"):
                result["role_model_fallbacks"] = {
                    role:[{key:profile[key] for key in ("id", "version", "name", "model_name")}
                          for profile in profiles]
                    for role, profiles in fallbacks.items()
                }
            if policy := config.get("role_model_policy"):
                result["role_model_policy"] = policy
            result["task_states"] = self.task_states(run_id)
        return result

    def record(self, category, id_, version=None):
        with self.db() as db:
            query = "SELECT version,content FROM agent_records WHERE category=? AND id=?"
            if version is None:
                row = db.execute(query + " ORDER BY version DESC LIMIT 1",(category,id_)).fetchone()
            else:
                row = db.execute(query + " AND version=?",(category,id_,version)).fetchone()
        return {**json.loads(row["content"]), "version": row["version"]} if row else None

    def records(self, category):
        with self.db() as db:
            rows = db.execute("""SELECT r.version,r.content FROM agent_records r JOIN
                (SELECT id,MAX(version) AS version FROM agent_records WHERE category=? GROUP BY id) v
                ON r.id=v.id AND r.version=v.version WHERE r.category=? ORDER BY r.id""",(category,category)).fetchall()
        return [{**json.loads(r["content"]), "version": r["version"]} for r in rows]

    def save_record(self, category, id_, content, create=False, expected_version=None):
        with self.lock, self.db() as db:
            db.execute("BEGIN IMMEDIATE")
            latest = db.execute("SELECT COALESCE(MAX(version),0) AS value FROM agent_records WHERE category=? AND id=?",(category,id_)).fetchone()["value"]
            if create and latest:
                raise ValueError(f"{id_} already exists")
            if expected_version is not None and latest != expected_version:
                raise ValueError("配置已有新版本，请重新打开后保存")
            version = latest + 1
            db.execute("INSERT INTO agent_records VALUES(?,?,?,?)",(category,id_,version,dumps(content)))
        return {**content,"version":version}

    def seed_record(self, category, id_, content):
        # Insert only the initial version, including when two services start together.
        conflict = "ON CONFLICT(category,id,version) DO NOTHING"
        with self.lock, self.db() as db:
            db.execute("INSERT INTO agent_records(category,id,version,content) VALUES(?,?,1,?) " + conflict,
                       (category, id_, dumps(content)))

    def task_states(self, run_id):
        return self.records(f"tasks:{run_id}")

    def task_state(self, run_id, task_id):
        return self.record(f"tasks:{run_id}",task_id)

    def save_task_state(self, run_id, task_id, **fields):
        return self.save_record(f"tasks:{run_id}",task_id,{"task_id":task_id, **fields})
    def list_runs(self):
        revision = "JSON_EXTRACT(c.content, '$.scene_revision')"
        with self.db() as db:
            rows = db.execute(f"""
                SELECT r.id, r.scene_id, r.requirement, r.status, r.decision_mode, r.demo_url,
                       r.created_at, r.updated_at, {revision} AS scene_revision,
                       json_extract(c.content,'$.discuss') AS discuss,
                       json_extract(c.content,'$.validation') AS validation,
                       json_extract(c.content,'$.team_source') AS team_source,
                       json_extract(c.content,'$.parent_run_id') AS parent_run_id,
                       json_extract(c.content,'$.iteration') AS iteration,
                       (SELECT MAX(created_at) FROM conversation_turns WHERE run_id=r.id) AS last_message_at
                FROM runs r LEFT JOIN agent_records c
                  ON c.category = 'run_config' AND c.id = r.id AND c.version = 1
                ORDER BY r.created_at DESC
            """).fetchall()
        return [{**dict(r), "discuss":bool(r["discuss"]) if r["discuss"] is not None else None,
                 "validation":json.loads(r["validation"]) if r["validation"] else None} for r in rows]
    def event(self, run_id: str, type_: str, actor: str, payload: Any):
        with self.lock,self.db() as db:
            db.execute("BEGIN IMMEDIATE")
            return self._append(db,run_id,type_,actor,payload)
    def events(self, run_id: str):
        with self.db() as db: rows=db.execute("SELECT * FROM events WHERE run_id=? ORDER BY seq",(run_id,)).fetchall()
        return [{**dict(r),"payload":json.loads(r["payload"])} for r in rows]
    def artifact(self, run_id: str, artifact_id: str, content: dict, producer: str, visibility: list[str], source_refs: list[str]|None=None):
        with self.lock,self.db() as db:
            db.execute("BEGIN IMMEDIATE")
            version=db.execute("SELECT COALESCE(MAX(version),0)+1 AS value FROM artifacts WHERE run_id=? AND artifact_id=?",(run_id,artifact_id)).fetchone()["value"]
            db.execute("INSERT INTO artifacts VALUES(?,?,?,?,?,?,?,?)",(run_id,artifact_id,version,producer,dumps(visibility),dumps(source_refs or []),dumps(content),now()))
        self.event(run_id,"artifact_created",producer,{"artifact_id":artifact_id,"version":version,"source_refs":source_refs or []})
        return {"artifact_id":artifact_id,"version":version}
    def sync_worker_result(self, run_id, task_id, attempt, remote, events, artifacts, worker, result_sha256):
        """Atomically merge one remote attempt and map its artifact versions.

        A worker's versions are local to its own database. The coordinator assigns
        new versions and rewrites every reference in the same transaction, so a
        retry either applies the complete result or changes nothing.
        """
        category = "tasks:" + run_id
        with self.lock, self.db() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("""SELECT version,content FROM agent_records
                WHERE category=? AND id=? ORDER BY version DESC LIMIT 1""", (category, task_id)).fetchone()
            if row:
                local = json.loads(row["content"])
                synced = local.get("remote_sync") or {}
                if synced.get("attempt") == attempt:
                    if synced.get("result_sha256") != result_sha256:
                        raise ValueError("同一工作端尝试返回了不同结果")
                    return False
            artifact_rows = {(row["artifact_id"], row["version"]): row for row in artifacts}
            artifact_versions = {}
            for event in sorted(events, key=lambda item: item["seq"]):
                payload = json.loads(json.dumps(event["payload"], ensure_ascii=False))
                if event["type"] == "artifact_created":
                    key = (payload["artifact_id"], payload["version"])
                    if key in artifact_versions:
                        raise ValueError("工作端产物事件重复")
                    artifact = artifact_rows.get(key)
                    if artifact is None:
                        raise ValueError("工作端产物事件与内容不匹配")
                    version = db.execute("""SELECT COALESCE(MAX(version),0)+1 AS value FROM artifacts
                        WHERE run_id=? AND artifact_id=?""", (run_id, key[0])).fetchone()["value"]
                    db.execute("INSERT INTO artifacts VALUES(?,?,?,?,?,?,?,?)",
                               (run_id,key[0],version,artifact["producer"],dumps(artifact["visibility"]),
                                dumps(artifact["source_refs"]),dumps(artifact["content"]),artifact["created_at"]))
                    artifact_versions[key] = version
                    payload["version"] = version
                reference = payload.get("artifact_ref")
                if reference:
                    key = (reference.get("artifact_id"), reference.get("version"))
                    if key in artifact_versions:
                        payload["artifact_ref"] = {**reference, "version":artifact_versions[key]}
                self._append(db, run_id, event["type"], event["actor"], payload)
            fields = {key:remote[key] for key in ("status", "message_id", "artifact_ref", "error") if key in remote}
            if reference := fields.get("artifact_ref"):
                key = (reference.get("artifact_id"), reference.get("version"))
                if key not in artifact_versions:
                    raise ValueError("工作端完成状态缺少已合并产物")
                fields["artifact_ref"] = {**reference, "version":artifact_versions[key]}
            content = {"task_id":task_id, "attempt":attempt, **fields,
                       "remote_sync":{"attempt":attempt, "worker_id":worker["id"],
                                      "model_name":worker.get("model_name"), "result_sha256":result_sha256}}
            db.execute("INSERT INTO agent_records VALUES(?,?,?,?)",
                       (category, task_id, (row["version"] + 1) if row else 1, dumps(content)))
            self._append(db, run_id, "worker_result_synced", "platform", {
                "task_id":task_id, "attempt":attempt, "worker_id":worker["id"],
                "model_name":worker.get("model_name"), "events":len(events),
                "artifacts":len(artifact_versions), "state":remote["status"],
                "result_sha256":result_sha256,
            })
        return True

    def artifacts(self, run_id: str):
        with self.db() as db: rows=db.execute("SELECT * FROM artifacts WHERE run_id=? ORDER BY created_at,version",(run_id,)).fetchall()
        return [self.decode_artifact(r) for r in rows]
    @staticmethod
    def decode_artifact(row):
        return {**dict(row), **{key: json.loads(row[key]) for key in ("visibility", "source_refs", "content")}}
    def latest_artifact(self, run_id: str, artifact_id: str, *, version=None):
        with self.db() as db:
            sql = "SELECT * FROM artifacts WHERE run_id=? AND artifact_id=?"
            row = (db.execute(sql + " ORDER BY version DESC LIMIT 1", (run_id, artifact_id)) if version is None else
                   db.execute(sql + " AND version=?", (run_id, artifact_id, version))).fetchone()
        return self.decode_artifact(row) if row else None
    def conflict(self, run_id: str, title: str, options: list[dict]):
        conflict_id="conflict-"+uuid.uuid4().hex[:10]
        options=[{**option,"id":option.get("id") or f"option-{index+1}"} for index,option in enumerate(options)]
        with self.lock,self.db() as db: db.execute("INSERT INTO conflicts VALUES(?,?,?,?,?,?,?)",(conflict_id,run_id,title,dumps(options),"open",None,now()))
        self.event(run_id,"conflict_detected","platform",{"conflict_id":conflict_id,"title":title,"options":options})
        return conflict_id
    def decide(self, run_id: str, conflict_id: str, decision: dict, *, amended=None, resume=False):
        with self.lock,self.db() as db:
            db.execute("BEGIN IMMEDIATE")
            row=db.execute("SELECT run_id,options,status FROM conflicts WHERE id=?",(conflict_id,)).fetchone()
            if not row or row["run_id"]!=run_id:raise KeyError(conflict_id)
            if row["status"]!="open":raise ValueError("conflict has already been decided")
            options = json.loads(row["options"])
            option_ids={option.get("id") for option in options}
            if amended:
                if decision.get("based_on") not in option_ids or amended["id"] in option_ids:
                    raise ValueError("改案依据已失效")
                options.append(amended)
                option_ids.add(amended["id"])
            if decision.get("option_id") not in option_ids:raise ValueError("option_id is not part of this conflict")
            if resume and not db.execute("UPDATE runs SET status='queued',updated_at=? WHERE id=? AND status='waiting_decision'",
                                        (now(),run_id)).rowcount:
                raise ValueError("当前无需裁决")
            db.execute("UPDATE conflicts SET status='decided',options=?,decision=? WHERE id=?",
                       (dumps(options),dumps(decision),conflict_id))
            self._append(db, run_id, "conflict_decided", decision.get("operator","unknown"),
                         {"conflict_id":conflict_id,**decision,**({"amended":amended} if amended else {})})

    @staticmethod
    def _append(db, run_id, name, actor, payload):
        seq = db.execute("SELECT COALESCE(MAX(seq),0)+1 FROM events WHERE run_id=?", (run_id,)).fetchone()[0]
        db.execute("INSERT INTO events VALUES(?,?,?,?,?,?)", (run_id,seq,name,actor,dumps(payload),now()))
        return seq

    def reject(self, run_id, conflict_id, rationale, actor, affected):
        # Invalidate both proposals and all their descendants in the same commit.
        with self.lock, self.db() as db:
            db.execute("BEGIN IMMEDIATE")
            if not db.execute("UPDATE conflicts SET status='superseded' WHERE id=? AND run_id=? AND status='open'",
                              (conflict_id,run_id)).rowcount:
                raise ValueError("裁决已失效")
            if not db.execute("UPDATE runs SET status='queued',updated_at=? WHERE id=? AND status='waiting_decision'",
                              (now(),run_id)).rowcount:
                raise ValueError("当前无需裁决")
            category = "tasks:" + run_id
            for key in affected:
                row = db.execute("SELECT version,content FROM agent_records WHERE category=? AND id=? ORDER BY version DESC LIMIT 1",
                                 (category,key)).fetchone()
                if row:
                    state = dict(task_id=key, status="invalidated", attempt=json.loads(row["content"]).get("attempt",0))
                    db.execute("INSERT INTO agent_records VALUES(?,?,?,?)", (category,key,row["version"]+1,dumps(state)))
            self._append(db, run_id, "offers_rejected", actor, {"conflict_id":conflict_id,
                         "rationale":rationale, "affected_tasks":affected})
            self._append(db, run_id, "conflict_superseded", "platform", {"conflict_id":conflict_id, "reason":"退回全部提案"})

    def revision_request(self, run_id):
        with self.db() as db:
            row = db.execute("SELECT payload FROM events WHERE run_id=? AND type='offers_rejected' ORDER BY seq DESC LIMIT 1",
                             (run_id,)).fetchone()
        return json.loads(row["payload"])["rationale"] if row else None
    def conflicts(self, run_id: str):
        with self.db() as db: rows=db.execute("SELECT * FROM conflicts WHERE run_id=? ORDER BY created_at",(run_id,)).fetchall()
        return [{**dict(r),"options":json.loads(r["options"]),"decision":json.loads(r["decision"]) if r["decision"] else None} for r in rows]
    def supersede_conflicts(self, run_id):
        with self.lock,self.db() as db:
            count = db.execute("UPDATE conflicts SET status='superseded' WHERE run_id=? AND status IN ('open','decided')", (run_id,)).rowcount
        if count:
            self.event(run_id,"conflict_superseded","platform",{"reason":"方案重做，须重新裁决"})
    def metrics(self, run_id: str):
        with self.db() as db:
            events = db.execute("""SELECT type,actor,created_at,
                json_extract(payload,'$.duration_ms') duration,
                json_extract(payload,'$.usage.total_tokens') tokens
                FROM events WHERE run_id=? ORDER BY seq""", (run_id,)).fetchall()
        config = self.record("run_config",run_id)
        team = config["team_snapshot"]["agents"] if config else []
        ids = {agent["id"] for agent in team} or {"product","domain","architect","frontend","developer","tester"}
        actors={e["actor"] for e in events if e["actor"] in ids}
        interventions = {"conflict_decided","offers_rejected","recalculation_requested","iteration_requested","run_paused","run_resumed","run_cancelled","task_cancelled","model_request_approved","task_redo_requested"}
        counts = [e["tokens"] for e in events if e["type"]=="model_response" and isinstance(e["tokens"], int)]
        waiting = None
        wait_ms = 0
        for event in events:
            if event["type"] == "conflict_detected":
                waiting = datetime.fromisoformat(event["created_at"])
            elif waiting and event["type"] in ("conflict_decided","offers_rejected","conflict_superseded"):
                if event["actor"] not in ("agent-vote","rule-arbiter","model-review"):
                    wait_ms += round((datetime.fromisoformat(event["created_at"]) - waiting).total_seconds()*1000)
                waiting = None
        return {"agent_participation":len(actors),"event_count":len(events),
                "model_calls":sum(e["type"]=="model_request" for e in events),
                "model_duration_ms":sum(e["duration"] or 0 for e in events if e["type"]=="model_response"),
                "tool_duration_ms":sum(e["duration"] or 0 for e in events if e["type"]=="mcp_result"),
                "reported_tokens":sum(counts) if counts else None,"usage_reports":len(counts),
                "decision_wait_ms":wait_ms,
                "repair_count":sum(e["type"] in ("automatic_repair","task_redo_requested","offers_rejected") for e in events),
                "human_interventions":sum(e["type"] in interventions and e["actor"] == "local-user" for e in events),
                "mcp_calls":sum(e["type"]=="mcp_call" for e in events),
                "a2a_messages":sum(e["type"]=="a2a_message" for e in events)}
    def export_replay(self, run_id: str):
        return {"manifest":{"format":"agent-replay/v1","run_id":run_id,"exported_at":now()},"run":self.get_run(run_id),"events":self.events(run_id),"artifacts":self.artifacts(run_id),"conflicts":self.conflicts(run_id)}
