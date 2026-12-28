"""Keep test databases and workspaces separate from workbench runs."""

import pytest


@pytest.fixture(autouse=True)
def isolate_runs(tmp_path, monkeypatch):
    from app import settings

    monkeypatch.setattr(settings, "RUNS", tmp_path / "runs")
    monkeypatch.delenv("WORKBENCH_DB", raising=False)
