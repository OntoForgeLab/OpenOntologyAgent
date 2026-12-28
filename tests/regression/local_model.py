"""Serve fixed model answers over Chat Completions on the loopback interface.

Only inference is simulated. Frozen responses keep the baseline independent
of future changes to the published demos. Each task still queries objects,
validates proposals, builds its own app and runs the browser checks.
"""
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path


class ExampleModel:
    def __init__(self):
        self.errors = []
        self.calls = []
        self.scene = None
        self.entered = threading.Event()
        self.release = threading.Event()
        self.release.set()

    def select(self, scene, *, hold=False):
        path = Path(__file__).with_name("fixtures") / (scene + ".json")
        self.artifacts = json.loads(path.read_bytes())
        self.files = self.artifacts["files"]
        self.scene = scene
        self.entered.clear()
        if hold:
            self.release.clear()
        else:
            self.release.set()

    def answer(self, body):
        system, user = [msg["content"] for msg in body["messages"]]
        if user == "Reply OK.":
            return "OK"
        if not self.scene:
            raise ValueError("Select a scene before starting a task")
        a = self.artifacts
        if "source_first" in system:
            requirement = a["requirements"]
            if requirement["request"] not in user:
                raise ValueError("Unexpected scene or requirement")
            self.entered.set()
            if not self.release.wait(45):
                raise TimeoutError("No release after pause")
            return dict(requirement["routing"], tasks=requirement["tasks"], acceptance=requirement["criteria"])
        if "你是本体领域专家" in system:
            obj = a["objects"]
            if "首轮只按类型" in user:
                return {"calls": [{"tool": "ontology_query_objects", "arguments": {"type": obj["type"]}}]}
            # The expert fetches missing relationships before accepting done.
            return {"done": True, "type": obj["type"], "target": obj["target"]}
        if "独立拟案" in system:
            plan = a["domain_plan" if "领域专家独立拟案" in system else "metric_plan"]
            return {key: plan[key] for key in ("objective", "title", "rationale", "risk", "assignments")
                    if key in plan}
        if "依据 criteria" in system:
            return {key: a["mediation"][key] for key in ("preferred", "conflict", "reason")}
        if "依据拆解任务" in system:
            return {key: a["design"][key] for key in ("design", "interactions", "charts")}
        if "对照原始验收条件" in system:
            return a["review"]
        if "index_html" in user and "styles_css" in user:
            return {"index_html": self.files["index.html"], "styles_css": self.files["styles.css"]}
        if "你是网页开发" in system:
            return self.files["app.js"]
        raise ValueError("Unexpected prompt category: " + system[:30])

    def server(self):
        model = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_POST(self):
                if self.path != "/v1/chat/completions":
                    self.send_error(404)
                    return
                try:
                    body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                    model.calls.append(body["model"])
                    result = model.answer(body)
                except Exception as exc:
                    model.errors.append(str(exc))
                    self.send_error(400, "Unsupported fixture request")
                    return
                content = result if isinstance(result, str) else json.dumps(result, ensure_ascii=False)
                raw = json.dumps({
                    "id": "local-fixture", "object": "chat.completion", "created": 1,
                    "model": body["model"], "choices": [{"index": 0, "finish_reason": "stop",
                    "message": {"role": "assistant", "content": content}}],
                }).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                try:
                    self.wfile.write(raw)
                except BrokenPipeError:
                    pass  # A cancelled task may have already closed the connection.

        return ThreadingHTTPServer(("127.0.0.1", 0), Handler)
