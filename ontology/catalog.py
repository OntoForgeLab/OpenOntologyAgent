"""SQLite-backed catalog. Historical reads use the exact pinned publication."""
from contextlib import contextmanager
import json
from pathlib import Path
import sqlite3

from . import contracts, metrics, validation
from .catalog_import import import_catalog
from .publications import CODE, Problem, compose, decode, digest, domain, encode, now, prepare, require, rules, split_model
from .registry import Registry


@contextmanager
def connect(path, cube=None):
    # FastAPI may enter, use and close a request-scoped connection on different workers.
    # Each request owns its connection exclusively.
    db = sqlite3.connect(path, timeout=30, check_same_thread=False)
    try:
        db.execute("PRAGMA foreign_keys=ON")
        yield Catalog(db, cube)
    finally:
        db.close()


def same(a, b):
    return dict(a, revision="") == dict(b, revision="")


def preview_changes(old, new):
    changed = []
    for a, b, fields in (
        (old["scene"], new["scene"], dict(name="名称", summary="简介", business_rules="业务规则",
                                         business_rules_source="业务规则来源", team_id="团队绑定")),
        (old, new, dict(models="领域模型", objects="对象", links="关系", metrics="指标")),
        (old["scene"].get("delivery", {}), new["scene"]["delivery"],
         dict(discussion="协商设置", validation="强制核验", workspace="应用交互与验收", requirement="需求",
              acceptance="验收条件", team="团队", agents="角色", specialty="专业方向", dispatch="调度规则", experience="应用展示")),
    ):
        changed.extend(label for k, label in fields.items() if a.get(k) != b.get(k))
    return changed or ["版本或绑定信息"]


class Catalog:
    def __init__(self, db, cube=None):
        self.db = db
        self.cube = cube
        self.functions = Registry(self)

    def one(self, sql, *params):
        row = self.db.execute(sql, params).fetchone()
        return row[0] if row else None

    def initialize(self, folder):
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.executescript(Path(__file__).with_name("sqlite.sql").read_text())
        self.functions.initialize()
        if folder.is_file():
            return import_catalog(self, json.loads(folder.read_bytes()))
        require(folder.is_dir(), f"场景包目录不存在 {folder}")
        for path in sorted((folder.parent / "domain-models").glob("*.json")):
            self.import_model(json.loads(path.read_bytes()))
        for path in sorted(folder.glob("*.json")):
            pkg = json.loads(path.read_bytes())
            sid = pkg["scene"]["id"]
            latest = self.latest(sid)
            draft = self.draft(sid)
            if latest:
                if latest not in pkg.get("upgrade_from", []) or not draft or not same(draft, self.snapshot(sid)["scene"]):
                    continue
            elif draft:
                continue
            self.import_package(pkg, latest)

    def save_template(self, template, activate):
        key = template["id"], template["revision"]
        self.db.execute("INSERT OR IGNORE INTO ontology_domain_template_versions VALUES (?,?,?)", (*key, encode(template)))
        if activate:
            self.db.execute("""INSERT INTO ontology_domain_template_latest VALUES (?,?)
                ON CONFLICT(template_id) DO UPDATE SET revision=excluded.revision""", key)

    def import_model(self, raw, preview=False):
        doc = decode(contracts.ModelDefinition, raw)
        model, measures = split_model(doc)
        template = domain([model], measures)
        mid, rev = model["id"], model["revision"]
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            previous = self.one("SELECT definition FROM ontology_model_versions WHERE model_id=? AND revision=?", mid, rev)
            require(not previous or json.loads(previous) == doc, f"领域模型 {mid}@{rev} 已存在，请使用新版本", 409)
            if not preview and not previous:
                self.db.execute("INSERT INTO ontology_model_versions VALUES (?,?,?)", (mid, rev, encode(doc)))
                self.save_template(template, True)
        return doc

    def model(self, mid, rev):
        raw = self.one("SELECT definition FROM ontology_model_versions WHERE model_id=? AND revision=?", mid, rev)
        require(raw, f"找不到领域模型 {mid}@{rev}，请先导入对应版本")
        return json.loads(raw)

    def template(self, tid, rev):
        raw = self.one("SELECT definition FROM ontology_domain_template_versions WHERE template_id=? AND revision=?", tid, rev)
        require(raw, "领域模板版本不存在", 404)
        return json.loads(raw)["base"]

    def describe(self, tid, rev):
        snap = self.template(tid, rev)
        scene = snap["scene"]
        result = dict(id=tid, revision=rev, name=scene["name"], summary=scene["summary"],
                      models=snap["models"], metrics=snap["metrics"],
                      object_types=sum(len(m["objects"]) for m in snap["models"]),
                      link_types=sum(len(m["links"]) for m in snap["models"]))
        for key in ("business_rules", "kind", "data_snapshot", "team_id"):
            if scene.get(key) or (key == "business_rules" and key in scene):
                result[key] = scene[key]
        if scene.get("data_snapshot"):
            latest = self.one("SELECT revision FROM ontology_domain_template_latest WHERE template_id=?", tid)
            if latest:
                current = self.template(tid, latest)["scene"]
                result.update(name=current["name"], summary=current["summary"])
        return result

    def templates(self):
        return [self.describe(*row) for row in self.db.execute(
            "SELECT template_id,revision FROM ontology_domain_template_latest ORDER BY template_id")]

    def models(self):
        result = {}
        for t in self.templates():
            for model in t["models"]:
                result.setdefault(model["id"], model)
        return list(result.values())

    def latest(self, sid):
        return self.one("SELECT revision FROM ontology_scene_latest WHERE scene_id=?", sid) or ""

    def draft(self, sid):
        doc = self.one("SELECT config FROM ontology_scene_drafts WHERE scene_id=?", sid)
        return json.loads(doc) if doc else None

    def scene(self, sid):
        scene = self.draft(sid)
        require(scene, "场景不存在", 404)
        return decode(contracts.Scene, dict(scene, revision=self.latest(sid)))

    def scenes(self):
        results = []
        for sid, in self.db.execute("SELECT scene_id FROM ontology_scene_drafts ORDER BY scene_id"):
            scene = self.scene(sid)
            if scene.get("revision"):
                published = self.snapshot(sid)["scene"]
                if not same(scene, published):
                    scene["has_changes"] = True
                if published.get("team_id"):
                    scene["published_team_id"] = published["team_id"]
            results.append(scene)
        return results

    def snapshot(self, sid, rev="", role="admin"):
        rev = rev or self.latest(sid)
        require(isinstance(sid, str) and isinstance(rev, str), "场景或版本格式错误")
        if not rev and self.draft(sid):
            require(False, "请先发布场景", 409)
        raw = self.one("SELECT snapshot FROM ontology_scene_revisions WHERE scene_id=? AND revision=?", sid, rev)
        require(raw, "场景版本不存在", 404)
        snap = json.loads(raw)
        # Preserve the published field order for byte-identical offline builds.
        snap["scene"] = decode(contracts.Scene, snap["scene"])
        if role != "admin":
            snap["objects"] = [obj for obj in snap["objects"] if not obj.get("visibility") or role in obj["visibility"]]
            allowed = {obj["id"] for obj in snap["objects"]}
            snap["links"] = [link for link in snap["links"] if link["source"] in allowed and link["target"] in allowed]
        return snap

    def read(self, sid, rev, role, for_run=False):
        snap = self.snapshot(sid, rev, role)
        if for_run:
            try:
                validation.binding(snap, self.functions)
            except ValueError as exc:
                raise Problem(str(exc), 422) from exc
        if snap["metrics"]:
            snap["metric_results"] = {m["id"]: metrics.query(snap, m["id"], self.cube)
                                      for m in sorted(snap["metrics"], key=lambda m: m["id"])}
        return snap

    def datasets(self):
        result = {}
        for raw, in self.db.execute("SELECT snapshot FROM ontology_scene_revisions ORDER BY rowid"):
            snap = json.loads(raw)
            scene = snap["scene"]
            key = scene["data_snapshot"]
            if key in result or not scene.get("delivery"):
                continue
            refs = [dict(id=m["id"], revision=m["revision"]) for m in snap["models"]]
            result[key] = dict(id=key, name=scene["name"], kind=scene["kind"], model_ids=scene["model_ids"],
                               model_refs=refs, metric_ids=scene.get("metric_ids"))
            if "business_rules" in scene:
                result[key]["business_rules"] = scene["business_rules"]
        return [result[k] for k in sorted(result)]

    def dataset(self, key, models=(), measures=(), *, metadata=False):
        rows = self.db.execute("""SELECT snapshot FROM ontology_scene_revisions
            WHERE json_extract(CAST(snapshot AS TEXT), '$.scene.data_snapshot')=?
            ORDER BY json_array_length(CAST(snapshot AS TEXT),'$.models') DESC,
                     json_array_length(CAST(snapshot AS TEXT),'$.metrics') DESC, revision""", (key,))
        for raw, in rows:
            snap = json.loads(raw)
            if set(models) <= set(snap["scene"]["model_ids"]) and set(measures) <= {m["id"] for m in snap["metrics"]}:
                if metadata:
                    snap["objects"], snap["links"] = [], []
                    snap["scene"].pop("metric_ids", None)
                return snap
        require(False, "数据快照不存在或与模型不兼容", 404 if metadata else 400)

    def source(self, scene):
        tid = scene.get("template_id")
        if not tid:
            return self.dataset(scene["data_snapshot"], scene["model_ids"] or (), scene.get("metric_ids", [])), None
        template = self.template(tid, scene["template_revision"])
        base = template["scene"]
        require(not scene["model_ids"] or scene["model_ids"] == base["model_ids"], "模板绑定的模型不能修改")
        if base["data_snapshot"]:
            require(scene["data_snapshot"] in ("", base["data_snapshot"]), "归档模板的数据版本不可修改")
            return template, base
        extra = set(scene.get("metric_ids", [])) - set(base.get("metric_ids", []))
        snap = self.dataset(scene["data_snapshot"], base["model_ids"], extra)
        snap["models"] = template["models"]
        snap["metrics"] = template["metrics"] + [m for m in snap["metrics"] if m["id"] not in base.get("metric_ids", [])]
        return snap, base

    def build(self, scene):
        source, base = self.source(scene)
        seed = source["scene"]
        scene = dict(scene, revision="", kind=scene["kind"] or seed["kind"])
        if not scene.get("delivery") and seed.get("delivery"):
            scene["delivery"] = seed["delivery"]
        team = (scene.get("delivery") or {}).get("team") or {}
        scene.setdefault("team_id", team.get("id", ""))
        if base:
            scene.update(data_snapshot=seed["data_snapshot"], model_ids=base["model_ids"])
            scene.setdefault("metric_ids", base.get("metric_ids", []))
            if base["data_snapshot"] and not scene["team_id"]:
                scene["team_id"] = base.get("team_id", "")
        if scene.get("business_rules_source") == "dataset":
            scene["business_rules"] = seed.get("business_rules")
        rules(scene, seed.get("business_rules"), (base or {}).get("business_rules"))
        require(scene["kind"] == seed["kind"], "业务类型与数据不匹配")
        snap = compose(scene, source["models"], source["objects"], source["links"], source["metrics"])
        validation.delivery(snap, self.functions)
        return snap

    def save(self, raw, sid=None):
        create = sid is None
        if not create:
            require(not raw.get("id") or raw["id"] == sid, "请求路径和场景编码不一致")
            raw["id"] = sid
        scene = decode(contracts.Scene, raw)
        sid = scene["id"]
        require(CODE.fullmatch(sid) and scene["name"].strip() and len(scene["name"].encode()) <= 320, "请检查场景编码和名称")
        prior = self.draft(sid)
        if create:
            require(not prior, "场景已存在", 409)
        else:
            require(prior, "场景不存在", 404)
            if scene.get("business_rules") is not None and scene.get("business_rules") != prior.get("business_rules") and (
                    scene.get("business_rules_source") == prior.get("business_rules_source")):
                scene["business_rules_source"] = "scene" if scene["business_rules"].strip() else "disabled"
            for fields in (("delivery",), ("business_rules", "business_rules_source"), ("template_id", "template_revision")):
                if not any(k in scene for k in fields):
                    scene.update({k: prior[k] for k in fields if k in prior})
            require(all(scene.get(k) == prior.get(k) for k in ("template_id", "template_revision")), "不能切换来源模板版本")
        if scene.get("template_id") and not scene.get("template_revision"):
            scene["template_revision"] = self.one("SELECT revision FROM ontology_domain_template_latest WHERE template_id=?",
                                                  scene["template_id"])
            require(scene["template_revision"], "模板不存在", 404)
        require(not scene.get("template_revision") or scene.get("template_id"), "缺少模板编码")
        saved = self.build(scene)["scene"]
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            require(self.draft(sid) == prior, "草稿已变化，请重新加载", 409)
            self.write_draft(saved)
        return self.scene(sid)

    def write_draft(self, scene):
        self.db.execute("""INSERT INTO ontology_scene_drafts VALUES (?,?)
            ON CONFLICT(scene_id) DO UPDATE SET config=excluded.config""", (scene["id"], encode(scene)))

    def record(self, snap):
        scene = snap["scene"]
        sid, rev = scene["id"], scene["revision"]
        self.db.execute("""INSERT OR IGNORE INTO ontology_scene_revisions(scene_id,revision,snapshot,published_at)
                           VALUES (?,?,?,?)""", (sid, rev, encode(snap), now()))
        self.db.execute("""INSERT INTO ontology_scene_latest VALUES (?,?)
            ON CONFLICT(scene_id) DO UPDATE SET revision=excluded.revision""", (sid, rev))
        stamp = self.one("SELECT published_at FROM ontology_scene_revisions WHERE scene_id=? AND revision=?", sid, rev)
        return dict(scene_id=sid, revision=rev, snapshot_hash=rev, published_at=stamp)

    def publish(self, sid):
        scene = self.scene(sid)
        snap = self.build(scene)
        snap["scene"]["revision"] = digest(snap)
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            require(self.scene(sid) == scene, "草稿已变化", 409)
            return self.record(snap)

    def preview(self, snap):
        scene = snap["scene"]
        sid, rev = scene["id"], scene["revision"]
        current = self.latest(sid)
        old = self.snapshot(sid) if current else None
        draft = self.draft(sid)
        result = dict(scene=scene, revision=rev, model_count=len(snap["models"]), object_count=len(snap["objects"]),
                      link_count=len(snap["links"]), metric_count=len(snap["metrics"]))
        if current:
            result["current_revision"] = current
        if current == rev:
            effect = "unchanged"
        elif self.one("SELECT 1 FROM ontology_scene_revisions WHERE scene_id=? AND revision=?", sid, rev):
            effect = "historical"
        elif draft and (not old or not same(draft, old["scene"])):
            effect = "draft"
        else:
            effect = "update" if old else "create"
        if old and effect != "unchanged":
            result["changes"] = preview_changes(old, snap)
        return dict(result, effect=effect)

    def import_package(self, package, base="", *, preview=False):
        snap, template = prepare(package, self.model)
        validation.delivery(snap, self.functions)
        if preview:
            return self.preview(snap)
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            plan = self.preview(snap)
            if plan["effect"] == "unchanged":
                return snap["scene"]
            require(plan["effect"] in ("create", "update"), "已有草稿或历史版本，请使用新编码", 409)
            require(base == plan.get("current_revision", ""), "发布版本已变化，请重新预览", 409)
            registered = self.one("SELECT 1 FROM ontology_model_versions WHERE model_id=?", template["id"])
            self.save_template(template, not registered)
            self.write_draft(snap["scene"])
            self.record(snap)
        return snap["scene"]

    def review(self, sid, action, command, props, role):
        require(action == "register_evidence_review", "未定义此动作", 404)
        require(isinstance(command, str) and command.strip() and len(command.encode()) <= 128, "缺少有效的 command_id")
        require(isinstance(props, dict) and isinstance(props.get("revision", ""), str), "核验字段格式错误")
        fields = dict(object_id=180, conclusion=512, source_ref=1024)
        for key, limit in fields.items():
            v = props.get(key)
            require(isinstance(v, str) and v.strip() and len(v.encode()) <= limit, f"字段无效 {key}")
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            raw = self.one("SELECT receipt FROM ontology_evidence_commands WHERE scene_id=? AND command_id=?", sid, command)
            old = json.loads(raw) if raw else {}
            rev = props.get("revision") or old.get("properties", {}).get("revision")
            snap = self.snapshot(sid, rev, role)
            require(any(o["id"] == props["object_id"] for o in snap["objects"]), "对象不可见或不存在", 404)
            rev = snap["scene"]["revision"]
            values = dict({k: props[k] for k in fields}, revision=rev)
            if old:
                require(values == old["properties"], "相同命令对应了不同内容", 409)
                return old
            receipt = dict(scene_id=sid, command_id=command, properties=values, action=action, status="applied", created_at=now())
            self.db.execute("INSERT INTO ontology_evidence_commands VALUES (?,?,?)", (sid, command, encode(receipt)))
            self.db.execute("INSERT INTO ontology_evidence_reviews VALUES (?,?,?,?,?,?,?)",
                            (sid, command, rev, *(props[k] for k in fields), receipt["created_at"]))
        return receipt

    def reviews(self, sid, rev):
        self.scene(sid)
        return [json.loads(row[0]) for row in self.db.execute("""SELECT receipt FROM ontology_evidence_commands
                JOIN ontology_evidence_reviews USING(scene_id,command_id)
                WHERE scene_id=? AND (?='' OR scene_revision=?) ORDER BY created_at,command_id""", (sid, rev, rev))]
