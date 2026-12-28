"""Run the local ontology service with python -m ontology."""
import os
from pathlib import Path
import uvicorn

from .api import create_app


def main():
    folder = Path(os.getenv("RUNS_DIR", "data/workbench"))
    database = folder / "workbench.db"
    if not database.exists() and (folder / "agent.db").is_file():
        database = folder / "agent.db"
    app = create_app(os.getenv("WORKBENCH_DB", str(database)), os.getenv("ONTOLOGY_DATA", "data/scene-packages"),
                     os.getenv("ONTOLOGY_CUBE_COMMAND"))
    host, port = os.getenv("ONTOLOGY_ADDR", "127.0.0.1:8081").rsplit(":", 1)
    uvicorn.run(app, host=host.strip("[]") or "0.0.0.0", port=int(port), proxy_headers=False)


if __name__ == "__main__":
    main()
