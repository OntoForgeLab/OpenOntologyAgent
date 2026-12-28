"""Run or export applications from a running workbench."""

import argparse
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
import json
import os
from pathlib import Path
import sys
import time
from urllib.parse import urlsplit
import zipfile

import httpx

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "evaluation"))
from verify_delivery import ID, read_zip, verify_case  # noqa: E402


def config():
    path = ROOT / ".env"
    env = {}
    if path.exists():
        for line in path.read_text().splitlines():
            if "=" in line and not line.lstrip().startswith("#"):
                key, value = line.split("=", 1)
                env[key.strip()] = value.strip().strip('"').strip("'")
    return env | dict(os.environ)


def call(client, method, path, **kwargs):
    response = client.request(method, path, **kwargs)
    if response.status_code >= 400:
        raise ValueError(f"{method} {path}: HTTP {response.status_code}")
    return response


def json_result(response):
    payload = response.json()
    return payload.get("data", payload) if isinstance(payload, dict) else payload


def save(path, content):
    if path.is_symlink():
        raise ValueError("交付文件不允许符号链接")
    if path.exists():
        if path.read_bytes() != content:
            raise ValueError(f"Existing delivery differs: {path}")
        return
    with path.open("xb") as stream:
        stream.write(content)


def json_bytes(obj):
    return (json.dumps(obj, ensure_ascii=False, indent=2) + "\n").encode()


def export(client, run, scene_id, target):
    run_id = run.get("id") or run["run_id"]
    if not ID.fullmatch(run_id) or not ID.fullmatch(scene_id) or run["scene_id"] != scene_id:
        raise ValueError("Unexpected run identifier")
    prefix = f"/api/agent/runs/{run_id}"
    source = call(client, "GET", prefix + "/source/download").content
    replay = json_result(call(client, "GET", prefix + "/replay"))
    if replay["manifest"]["run_id"] != run_id or not replay["events"]:
        raise ValueError("Replay does not match the exported run")
    # Use the recorded run time so that exporting a frozen run is repeatable.
    replay["manifest"]["exported_at"] = run["updated_at"]
    snapshot = json.loads(read_zip(source)["data/snapshot.json"])
    if snapshot["scene"]["id"] != scene_id:
        raise ValueError("Source snapshot belongs to a different scene")
    demo = run["demo_url"]
    url = urlsplit(demo)
    if url.path not in {prefix + "/demo", f"/demo/{run_id}/"} or url.query or url.fragment or url.username or (
            url.netloc and url.hostname not in {"localhost", "127.0.0.1", client.base_url.host}):
        raise ValueError("The run returned a Demo URL outside the configured platform")
    html = call(client, "GET", url.path + (f"?{url.query}" if url.query else "")).content
    if b"scene-snapshot" not in html or b"app-title" not in html:
        raise ValueError("The Demo did not return the built offline HTML")
    artifacts = replay["artifacts"]
    reports = [item for item in artifacts if item.get("artifact_id") in {"TestReport", "BuildArtifact", "QualityReport"}]
    out = target / scene_id / run_id
    payloads = {
        "index.html": html, "source.zip": source, "replay.json": json_bytes(replay),
        "test-report.json": json_bytes(reports),
    }
    manifest = {
        "run_id": run_id, "scene_id": run["scene_id"], "scene_kind": snapshot["scene"]["kind"],
        "scene_revision": snapshot["scene"].get("revision"),
        "data_snapshot": snapshot["scene"]["data_snapshot"],
        "status": run["status"], "demo_url": demo, "source_revision": run.get("source_revision"),
        "files": {name: sha256(content).hexdigest() for name, content in payloads.items()},
    }
    agent = next(a["content"] for a in artifacts if a["artifact_id"] == "AgentManifest")
    if agent.get("runtime_sha256"):
        manifest["runtime_sha256"] = agent["runtime_sha256"]
    payloads["run-manifest.json"] = json_bytes(manifest)
    # Validate and preflight all destinations before writing any public output.
    verify_case(payloads)
    if any(path.is_symlink() for path in (target, out.parent, out)):
        raise ValueError("交付目录不允许符号链接")
    for name, content in payloads.items():
        file = out / name
        if file.is_symlink() or (file.exists() and file.read_bytes() != content):
            raise ValueError(f"交付路径已有其他内容 {file}")
    out.mkdir(parents=True, exist_ok=True)
    for name, content in payloads.items():
        save(out / name, content)
    return manifest


def deliver(kind, existing_id, target, timeout, origin, auth):
    if not ID.fullmatch(kind) or (existing_id and not ID.fullmatch(existing_id)):
        raise ValueError("场景或任务编码不合法")
    with httpx.Client(base_url=origin, timeout=25, auth=auth, trust_env=False) as client:
        if existing_id:
            run_id = existing_id
        else:
            snapshot = json_result(call(client, "GET", f"/api/ontology/scenes/{kind}/snapshot"))
            requirement = snapshot["scene"].get("delivery", {}).get("requirement")
            if not requirement:
                raise ValueError(f"{kind} 缺少示例需求")
            run = json_result(call(client, "POST", f"/api/agent/scenes/{kind}/runs", json={
                "requirement": requirement, "decision_mode": "rule",
            }))
            run_id = run.get("id") or run["run_id"]
            print(f"{kind}: {run_id}", flush=True)
        started = time.monotonic()
        last = None
        while time.monotonic() - started < timeout:
            run = json_result(call(client, "GET", f"/api/agent/runs/{run_id}"))
            status = run["status"]
            if status != last:
                print(f"{kind}: {status}", flush=True)
                last = status
            if status == "completed":
                return export(client, run, kind, target)
            if status in {"failed", "cancelled", "canceled", "waiting_decision", "paused"}:
                raise ValueError(f"{kind} {run_id}: {status}, {run.get('error') or '详情见运行回放'}")
            time.sleep(3)
    raise TimeoutError(f"{kind}: {run_id} is still running")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--scene")
    parser.add_argument("--run")
    parser.add_argument("--target", type=Path, default=ROOT / "deliverables/public")
    parser.add_argument("--timeout", type=int, default=900)
    args = parser.parse_args()
    if args.run and not args.scene:
        parser.error("--run requires --scene")
    env = config()
    auth = (env["DEMO_USERNAME"], env["DEMO_PASSWORD"]) if env.get("DEMO_USERNAME") and env.get("DEMO_PASSWORD") else None
    origin = env.get("APP_PUBLIC_ORIGIN") or f"http://127.0.0.1:{env.get('WEB_PORT', '15173')}"
    if args.scene:
        kinds = [args.scene]
    else:
        with httpx.Client(base_url=origin, timeout=25, auth=auth, trust_env=False) as client:
            scenes = json_result(call(client, "GET", "/api/ontology/scenes"))
        kinds = [scene["id"] for scene in scenes if scene.get("revision")]
        if not kinds:
            parser.error("尚无已发布场景")
    report, errors = {}, {}
    with ThreadPoolExecutor(max_workers=len(kinds)) as executor:
        jobs = {kind: executor.submit(deliver, kind, args.run, args.target, args.timeout, origin, auth) for kind in kinds}
        for kind, result in jobs.items():
            try:
                report[kind] = result.result()
            except (ValueError, httpx.HTTPError, KeyError, TimeoutError, zipfile.BadZipFile) as exc:
                errors[kind] = str(exc)
    print(json.dumps({"deliveries": report, "errors": errors}, ensure_ascii=False, indent=2))
    return 1 if errors else 0


if __name__ == "__main__":
    raise SystemExit(main())
