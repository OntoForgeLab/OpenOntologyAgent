"""Start a private workbench with no dependency on the developer's .env or DB."""
from contextlib import ExitStack, contextmanager
import os
from pathlib import Path
import secrets
import socket
import subprocess
import sys
import threading
import time
from types import SimpleNamespace

import httpx

from local_model import ExampleModel


ROOT = Path(__file__).resolve().parents[2]
SCENES = ("river-relief", "bay-coldchain", "supply-rubber")
CHROME = Path("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome")


def free_port():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def stop(child):
    if child.poll() is None:
        child.terminate()
        try:
            child.wait(timeout=5)
        except subprocess.TimeoutExpired:
            child.kill()
            child.wait()


@contextmanager
def workbench(folder):
    workspace = folder / "workbench"
    workspace.mkdir()
    auth = ("regression", secrets.token_hex(16))
    model = ExampleModel()
    env = {key: os.environ[key] for key in (
        "PATH", "HOME", "LANG", "TMPDIR", "PLAYWRIGHT_BROWSERS_PATH", "PLAYWRIGHT_CHROMIUM_EXECUTABLE"
    ) if key in os.environ}
    if CHROME.is_file():
        env.setdefault("PLAYWRIGHT_CHROMIUM_EXECUTABLE", str(CHROME))
    with ExitStack() as cleanup:
        server = cleanup.enter_context(model.server())
        threading.Thread(target=server.serve_forever, daemon=True).start()
        cleanup.callback(server.shutdown)
        cleanup.callback(model.release.set)
        gateway = f"http://127.0.0.1:{server.server_port}/v1"
        env.update(WORKBENCH_DB=str(workspace / "workbench.db"), RUNS_DIR=str(workspace),
                   DEMO_USERNAME=auth[0], DEMO_PASSWORD=auth[1], MODEL_BASE_URL=gateway,
                   MODEL_NAME="local-fixture", MODEL_API_KEY="", WORKER_MODE="standalone",
                   WORKBENCH_EVIDENCE_DIR=str(ROOT / "examples"), NO_PROXY="127.0.0.1,localhost",
                   ONTOLOGY_DATA=str(ROOT / "data/scene-packages"),
                   ONTOLOGY_CUBE_COMMAND=str(ROOT / "ontology/semantic-runtime/run.sh"))
        env["WORKBENCH_RUNTIME_SHA256"] = subprocess.check_output(
            [sys.executable, "scripts/delivery_identity.py"], cwd=ROOT, env=env, text=True).strip()

        def start(command, cwd, url, name):
            log = cleanup.enter_context((folder / (name + ".log")).open("ab"))
            proc = subprocess.Popen(command, cwd=cwd, env=env, stdout=log, stderr=subprocess.STDOUT)
            cleanup.callback(stop, proc)
            deadline = time.monotonic() + 60
            with httpx.Client(trust_env=False, timeout=2) as probe:
                while proc.poll() is None and time.monotonic() < deadline:
                    try:
                        if probe.get(url).status_code == 200:
                            return proc
                    except httpx.TransportError:
                        pass
                    time.sleep(.1)
            raise RuntimeError(f"{name} did not start, see {log.name}")

        addr = f"127.0.0.1:{free_port()}"
        onto = "http://" + addr
        env.update(ONTOLOGY_ADDR=addr, ONTOLOGY_BASE=onto, VITE_ONTOLOGY_ORIGIN=onto)

        def start_ontology():
            return start([sys.executable, "-m", "ontology"], ROOT, onto + "/health", "ontology")

        ontology_process = start_ontology()

        def restart_ontology():
            nonlocal ontology_process
            stop(ontology_process)
            ontology_process = start_ontology()

        agent_port = free_port()
        web_port = free_port()
        while web_port == agent_port:
            web_port = free_port()
        agent = f"http://127.0.0.1:{agent_port}"
        web = f"http://127.0.0.1:{web_port}"
        env.update(VITE_AGENT_ORIGIN=agent, A2A_BASE_URL=agent, AGENT_INTERNAL_URL=agent,
                   APP_PUBLIC_ORIGIN=web)
        start([sys.executable, "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1",
               "--port", str(agent_port)], ROOT / "agents", agent + "/health", "agent")
        # Exercise the production bundle. Use a fresh output directory even if a
        # developer already has the workbench running from this checkout.
        vite = ["node", "node_modules/vite/bin/vite.js"]
        dist = folder / "dist"
        with (folder / "build.log").open("w") as log:
            subprocess.run([*vite, "build", "--outDir", dist], cwd=ROOT / "web", env=env,
                           stdout=log, stderr=subprocess.STDOUT, timeout=120, check=True)
        start([*vite, "preview", "--outDir", dist, "--host", "127.0.0.1", "--port",
               str(web_port), "--strictPort"], ROOT / "web", web, "vite")
        api = cleanup.enter_context(httpx.Client(base_url=agent, auth=auth, trust_env=False, timeout=45))
        ontology = cleanup.enter_context(httpx.Client(base_url=onto, headers={"Origin": onto},
                                                     trust_env=False, timeout=45))
        yield SimpleNamespace(web=web, api=api, onto=ontology, auth=auth, folder=folder,
                              restart_ontology=restart_ontology,
                              model=model, gateway=gateway, chrome=env.get("PLAYWRIGHT_CHROMIUM_EXECUTABLE"),
                              fingerprint=env["WORKBENCH_RUNTIME_SHA256"])
