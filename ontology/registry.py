"""Publish function definitions only after reproducible trials against the same scene."""
from hashlib import sha256
import json
import re
import sqlite3

from . import execution as ops
from .publications import CODE, Problem, encode, now, ordered, require


def check_record(fn):
    require(fn["origin"] == "user" and fn["version"] >= 1 and CODE.fullmatch(fn["scene_id"])
            and ops.revision(fn) == fn["revision"] and sha256(fn["content"].encode()).hexdigest() == fn["source_sha256"],
            "自定义函数版本或源码摘要不一致")
    ops.required_base(fn)


def check_trials(fn, rev, args):
    op = args.get("operation")
    require(op in ("prepare", "compare", "validate") and (op == "validate") == ("proposal" in args)
            and (op == "compare") == ("plans" in args), "试算操作与提案或比较数据不匹配")
    if op == "prepare":
        return
    prior = fn.get("trials", {}).get("prepare", {})

    def conditions(values):
        return encode({k: v for k, v in values.items() if k not in ops.CONTROL}, sort=True)

    require(prior.get("passed") and prior["scene_revision"] == rev
            and conditions(prior["arguments"]) == conditions(args), "请先以相同条件通过准备试算", 409)
    if op == "validate":
        proposal = args["proposal"]
        require(isinstance(proposal, dict) and proposal and "preferred" not in proposal, "请提交有效的业务提案")
        if prior["result"].get("mapping") is True:
            require(isinstance(proposal.get("assignments"), dict), "请提交 assignments 映射")


class Registry:
    def __init__(self, store):
        self.store = store
        self.db = store.db

    def initialize(self):
        with self.db:
            for (code, rev), fn in ops.BUILTINS.items():
                self.db.execute("INSERT OR IGNORE INTO ontology_function_versions VALUES (?,?,?)", (code, rev, encode(fn)))
        for code, rev, data in self.db.execute("SELECT code,revision,definition FROM ontology_function_versions"):
            fn = json.loads(data)
            require((fn["code"], fn["revision"], fn["status"]) == (code, rev, "published"), "工作库函数记录无效")
            if fn["origin"] == "user":
                check_record(fn)
            else:
                require(fn["origin"] in ("archive", "registry") and sha256(fn["content"].encode()).hexdigest() == rev,
                        "内置函数版本无效")

    def versions(self):
        rows = self.db.execute("SELECT definition FROM ontology_function_versions WHERE json_extract(CAST(definition AS TEXT),'$.origin')='user' ORDER BY rowid")
        return list(ops.BUILTINS.values()) + [json.loads(row[0]) for row in rows]

    def drafts(self):
        return [json.loads(row[0]) for row in self.db.execute(
            "SELECT definition FROM ontology_function_workspace WHERE status='draft' ORDER BY code")]

    def bound(self, scene, optional=False):
        delivery = scene.get("delivery") or {}
        legacy = delivery.get("discussion", {}).get("function")
        binding = delivery.get("validation", {}).get("function")
        require("validation" not in delivery or binding and binding["code"] and binding["revision"], "缺少核验函数版本")
        require(not legacy or not binding or legacy == binding, "必检函数与旧协商函数版本不一致")
        binding = binding or legacy
        if not binding and optional and scene["kind"] not in ops.MANDATORY:
            return None
        require(binding, "场景未绑定已发布的必检函数")
        key = (binding["code"], binding["revision"])
        fn = ops.BUILTINS.get(key)
        if not fn:
            row = self.db.execute("SELECT definition FROM ontology_function_versions WHERE code=? AND revision=?", key).fetchone()
            require(row, "未找到已发布的业务函数")
            fn = json.loads(row[0])
            check_record(fn)
            require(fn["scene_id"] == scene["id"], "该函数只适用于创建时的业务场景")
        require(fn["status"] == "published" and fn["capability"] == scene["kind"] and ops.ref(fn) == binding,
                "业务能力或函数版本不匹配")
        return fn

    def base(self, scene):
        if scene["kind"] in ops.MANDATORY:
            fn = self.bound(scene)
            return ops.required_base(fn) if fn["origin"] == "user" else fn

    def working(self, code, version):
        row = self.db.execute("SELECT definition FROM ontology_function_workspace WHERE code=? AND version=?",
                              (code, version)).fetchone()
        require(row, "函数版本已变化，请重新加载", 409)
        fn = json.loads(row[0])
        require(fn["code"] == code and fn["version"] == version, "工作库函数记录不匹配")
        check_record(fn)
        return fn, row[0]

    def write(self, fn, prior, rev):
        # Compare the complete document, including trial evidence, at commit time.
        data = encode(fn)
        try:
            with self.db:
                self.db.execute("BEGIN IMMEDIATE")
                require(self.store.latest(fn["scene_id"]) == rev, "场景版本已变化", 409)
                if prior:
                    changed = self.db.execute("""UPDATE ontology_function_workspace SET version=?,status=?,definition=?
                        WHERE code=? AND definition=?""", (fn["version"], fn["status"], data, fn["code"], prior))
                    require(changed.rowcount == 1, "草稿或试算已变化", 409)
                else:
                    self.db.execute("INSERT INTO ontology_function_workspace VALUES (?,?,?,?)",
                                    (fn["code"], fn["version"], fn["status"], data))
                if fn["status"] == "published":
                    self.db.execute("INSERT INTO ontology_function_versions VALUES (?,?,?)", (fn["code"], fn["revision"], data))
        except sqlite3.IntegrityError as exc:
            raise Problem("编码或版本已存在", 409) from exc
        return fn

    def save(self, code, spec):
        sid = spec["scene_id"]
        version, prior = spec["version"], None
        require(re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]{0,63}", code) and version >= 0 and CODE.fullmatch(sid)
                and spec["name"].strip() and len(spec["name"]) <= 120 and len(spec["description"]) <= 4000
                and len(spec["content"].encode()) <= 32768, "请检查函数编码、名称、场景及源码长度")
        require(all(k[0] != code for k in ops.BUILTINS), "内置函数须另存新编码", 409)
        if version:
            current, prior = self.working(code, version)
            require(current["scene_id"] == sid, "不可切换业务场景", 409)
        snap = self.store.snapshot(sid, "", "public")
        base = self.base(snap["scene"])
        fields = ops.merge_fields(base, spec.get("input_fields", []))
        fn = dict(spec, name=spec["name"].strip(), code=code, version=version + 1, origin="user", status="draft",
                  capability=snap["scene"]["kind"], params=ops.PARAMS,
                  source_sha256=sha256(spec["content"].encode()).hexdigest())
        if fields:
            fn["input_fields"] = fields
        if base:
            fn["base_function"] = ops.ref(base)
        ops.validate_dependencies(fn, snap)
        fn["revision"] = ops.revision(fn)
        return self.write(fn, prior, snap["scene"]["revision"])

    def trial_snapshot(self, fn, rev):
        snap = self.store.snapshot(fn["scene_id"], "", "public")
        scene = snap["scene"]
        require(fn["status"] == "draft" and rev == scene["revision"] and scene["kind"] == fn["capability"]
                and fn.get("base_function") == ops.ref(self.base(scene)), "场景或函数版本已变化，请重新试算", 409)
        ops.interpret(fn)
        return snap

    def trial(self, code, spec):
        fn, prior = self.working(code, spec["version"])
        rev, args = spec["scene_revision"], spec["arguments"] or {}
        check_trials(fn, rev, args)
        snap = self.trial_snapshot(fn, rev)
        result = ops.evaluate(fn, snap, args)
        if args["operation"] == "prepare":
            fn["trials"] = {}
        proof = dict(scene_revision=rev, arguments=args, result=result["result"],
                     passed=not result.get("violation"), checked_at=now())
        if result.get("violation"):
            proof["violation"] = result["violation"]
        fn["trials"][args["operation"]] = proof
        return dict(result, draft=self.write(fn, prior, rev))

    def publish(self, code, version):
        fn, prior = self.working(code, version)
        trials = fn.get("trials", {})
        require(all(trials.get(op, {}).get("passed") for op in ("prepare", "validate")), "请先通过准备和核验试算", 409)
        rev = trials["prepare"]["scene_revision"]
        snap = self.trial_snapshot(fn, rev)
        for op in ("prepare", "validate"):
            check = trials[op]
            require(check["scene_revision"] == rev and check["arguments"]["operation"] == op, "试算版本或操作不匹配", 409)
            check_trials(fn, rev, check["arguments"])
            fresh = ops.evaluate(fn, snap, check["arguments"])
            require(not fresh.get("violation") and fresh["result"] == check["result"], "复算与试算结果不一致", 409)
        fn["status"] = "published"
        return self.write(fn, prior, rev)

    def run(self, scene, rev, role, args):
        require(rev, "须指定场景版本")
        snap = self.store.snapshot(scene, rev, role)
        fn = self.bound(snap["scene"])
        result = ops.evaluate(fn, snap, args)
        if fn["origin"] == "user" and args.get("operation") == "prepare" and not result.get("violation"):
            result["function_definition"] = {k: v for k, v in fn.items() if k != "trials"}
        return ordered(result)
