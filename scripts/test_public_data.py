"""Check that the public packages describe complete, consistent scenes."""
import json
import unittest
from pathlib import Path


class ScenePackageTests(unittest.TestCase):
    def test_price_event_reaches_companies_only_through_subject(self):
        """Regression for the empty raw-record page in run-f757a51fb84b."""
        data = Path(__file__).resolve().parents[1] / "data"
        scene = json.loads((data / "scene-packages/supply-rubber.json").read_text())
        edges = scene["links"]

        def destinations(sources, relation):
            return {e["target"] for e in edges if e["source"] in sources and e["type"] == relation}

        event = {"event-1"}
        self.assertEqual(destinations(event, "downstream"), set())
        products = destinations(event, "subject")
        self.assertEqual(products, {"product-4"})
        downstream = destinations(products, "downstream")
        self.assertEqual(len(downstream), 6)
        companies = {o["id"] for o in scene["objects"] if o["type"] == "company"}
        affected = {e["source"] for e in edges if e["type"] == "operates" and e["target"] in downstream}
        self.assertEqual(len(companies & affected), 38)
        self.assertEqual(len(companies), 103)

    def test_model_references_and_populated_instances(self):
        data = Path(__file__).resolve().parents[1] / "data"
        models = {}
        for path in (data / "domain-models").glob("*.json"):
            model = json.loads(path.read_text())
            ref = (model["id"], model["revision"])
            self.assertNotIn(ref, models)
            models[ref] = model
        self.assertTrue({"conflict-recovery", "emergency-shelter", "industry-supply", "port-logistics", "delta-relief"}
                        <= {name for name, _ in models})

        packages = sorted((data / "scene-packages").glob("*.json"))
        self.assertTrue({"iran-schools", "ukraine-hospital", "supply-rubber", "flood-shelter", "river-relief",
                         "bay-coldchain"} <= {p.stem for p in packages})
        for path in packages:
            with self.subTest(file=path.name):
                package = json.loads(path.read_text())
                self.assertEqual(package["format_version"], 1)
                self.assertNotIn("models", package)
                selected = [models[ref["id"], ref["revision"]] for ref in package["model_refs"]]
                objects = {item["id"]: item for item in package["objects"]}
                self.assertEqual(len(objects), len(package["objects"]))
                types = {item["id"]: item["fields"] for model in selected for item in model["objects"]}
                links = {item["id"]: item for model in selected for item in model["links"]}
                self.assertTrue(types and links and package["scene"]["delivery"]["requirement"])
                self.assertTrue(all(types.values()))
                self.assertEqual({obj["type"] for obj in objects.values()}, set(types))
                for obj in objects.values():
                    for field in types[obj["type"]]:
                        value = obj["properties"].get(field["name"])
                        if isinstance(value, str):
                            value = value.strip()
                        self.assertNotIn(value, (None, "", [], {}), (obj["id"], field["name"]))
                for link in package["links"]:
                    definition = links[link["type"]]
                    self.assertEqual(objects[link["source"]]["type"], definition["source"])
                    self.assertEqual(objects[link["target"]]["type"], definition["target"])
