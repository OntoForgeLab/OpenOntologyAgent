import json
from pathlib import Path

import pytest

from ontology.catalog import connect

ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture
def packages():
    return json.loads((ROOT / "tests/fixtures/catalog.json").read_bytes())


@pytest.fixture
def store(tmp_path):
    with connect(tmp_path / "workbench.db") as catalog:
        catalog.initialize(ROOT / "data/scene-packages")
        yield catalog


@pytest.fixture
def catalog(tmp_path):
    with connect(tmp_path / "workbench.db") as catalog:
        catalog.initialize(Path(__file__).with_name("catalog.json"))
        yield catalog
