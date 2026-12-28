"""Read single-file catalogs and keep user-edited descendants on pinned versions."""
from . import contracts
from .publications import compose, decode, digest, index, require


def unchanged(store, old, defaults, seed):
    if not old:
        return True
    if old.get("template_id"):
        if old["template_id"] != seed.get("template_id"):
            return False
        initial = store.template(old["template_id"], old["template_revision"])["scene"]
        if not initial["data_snapshot"]:
            return False
    else:
        initial = defaults.get(old["id"])
    ignore = {"revision", "template_id", "template_revision"}

    def config(scene):
        return {k: v for k, v in scene.items() if k not in ignore}

    return initial and config(initial) == config(old)


def import_catalog(store, catalog):
    models = [decode(contracts.Model, m) for m in catalog["models"]]
    require(models, "目录缺少模型")
    templates = {}
    defaults = index([decode(contracts.Scene, s) for s in catalog.get("legacy_defaults", [])])
    with store.db:
        store.db.execute("BEGIN IMMEDIATE")
        for domain in catalog.get("domain_definitions", []):
            if not set(domain["model_ids"]) <= index(models).keys():
                continue
            measures = domain.get("metrics", [])
            scene = {k: v for k, v in domain.items() if k != "metrics"}
            scene["metric_ids"] = list(index(measures))
            base = compose(scene, models, [], [], measures)
            for m in base["metrics"]:
                m.pop("scene_id", None)
            template = dict(id=scene["id"], revision=digest(base), base=base)
            store.save_template(template, True)
            templates.setdefault(frozenset(scene["model_ids"]), template)
        for item in catalog["scenes"]:
            scene = decode(contracts.Scene, item)
            sid = scene["id"]
            if not scene["model_ids"]:
                continue
            template = templates.get(frozenset(scene["model_ids"]))
            if template:
                scene.update(template_id=template["id"], template_revision=template["revision"])
            prior = store.draft(sid)
            if prior and not unchanged(store, prior, defaults, scene):
                if not store.latest(sid) or prior != store.snapshot(sid)["scene"]:
                    continue
                # Do not treat an edited, published preset as factory data.
                if prior.get("template_id") != scene.get("template_id"):
                    continue
                for key in ("template_revision", "revision", "data_snapshot"):
                    prior.pop(key, None)
                if not prior.get("team_id"):
                    prior["team_id"] = scene.get("team_id")
                if any(scene.get(k) != v for k, v in prior.items()):
                    continue

            def rows(key, cls):
                return [decode(cls, row) for row in catalog.get(key, []) if row.get("scene_id") == sid]

            snap = compose(scene, models, rows("objects", contracts.ObjectInstance),
                           rows("links", contracts.LinkInstance), rows("metrics", contracts.Metric))
            snap["scene"]["revision"] = digest(snap)
            store.write_draft(snap["scene"])
            store.record(snap)
