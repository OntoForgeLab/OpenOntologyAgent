"""Capture configured example questions from a published case, never the user's chat.

The verifier uses only the standard library. Capturing a new sample requires a
running workbench, authentication and a model. No headers or provider URLs are
included. These calls take place after delivery, outside the development run.
"""
import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import re
import sys
import time

FILE = "application-questions.json"
FORMAT = "application-questions/v1"


def require(value):
    if not value:
        raise ValueError("问答记录的字段、场景、应用版本、角色或问题不符")


def prompt_list(snapshot):
    roles = snapshot["scene"]["delivery"]["experience"]["roles"]
    return [(role, question) for role in roles for question in role["questions"]]


def check_answer(value, role):
    required = {"scope", "model_name", "model_version", "role", "reply", "evidence"}
    require(isinstance(value, dict) and required <= value.keys() <= required | {"table", "interpretation_unavailable"})
    require(value["scope"] == "交付快照" and value["role"] == role["name"]
            and type(value["model_version"]) is int and value["model_version"] > 0
            and isinstance(value["model_name"], str) and value["model_name"].strip())
    require(isinstance(value["reply"], str) and len(value["reply"]) <= 900)
    require(isinstance(value["evidence"], list) and 1 <= len(value["evidence"]) <= 6)
    cited = set()
    for fact in value["evidence"]:
        require(isinstance(fact, dict) and set(fact) == {"id", "title", "detail"}
                and all(isinstance(v, str) and v.strip() for v in fact.values())
                and re.fullmatch(r"E[1-9][0-9]*", fact["id"]) and fact["id"] not in cited)
        cited.add(fact["id"])
    if "table" in value:
        t = value["table"]
        require(isinstance(t, dict) and set(t) == {"title", "summary", "source", "kind", "rows"}
                and isinstance(t["rows"], list) and all(isinstance(v, str) for k, v in t.items() if k != "rows")
                and t["kind"] in ("balance", "items") and re.fullmatch(r"E[1-9][0-9]*", t["source"]))
        for row in t["rows"]:
            require(isinstance(row, dict) and set(row) == {"label", "value", "note"}
                    and all(isinstance(v, str) for v in row.values()))
    if "interpretation_unavailable" in value:
        require(value["interpretation_unavailable"] is True and not value["reply"] and value.get("table")
                and cited == {value["table"]["source"]})
    else:
        require(value["reply"].strip())


def check_capture(report, cases, snapshots):
    """Check case binding and response shape. Natural language still needs review."""
    require(isinstance(report, dict) and set(report) == {"format", "cases"} and report["format"] == FORMAT)
    require(isinstance(report["cases"], dict) and report["cases"].keys() == cases.keys() and cases)
    summary = {}
    for rid, case in cases.items():
        item = report["cases"][rid]
        fields = {"scene_id", "scene_revision", "html_sha256"}
        require(isinstance(item, dict) and set(item) == fields | {"samples"}
                and all(item[key] == case[key] for key in fields))
        expected = prompt_list(snapshots[rid])
        samples = item["samples"]
        require(isinstance(samples, list) and len(samples) == len(expected) and expected)
        passed = first = retries = tables = 0
        for sample, (role, question) in zip(samples, expected):
            require(isinstance(sample, dict) and set(sample) == {"role_id", "question", "attempts"}
                    and sample["role_id"] == role["id"] and sample["question"] == question)
            attempts = sample["attempts"]
            require(isinstance(attempts, list) and 1 <= len(attempts) <= 2)
            last = None
            for index, trial in enumerate(attempts):
                require(isinstance(trial, dict) and {"at", "status"} <= trial.keys()
                        and isinstance(trial["at"], str)
                        and type(trial["status"]) is int)
                at = datetime.fromisoformat(trial["at"])
                require(at.tzinfo and (last is None or last <= at))
                last = at
                if trial["status"] != 200:
                    require(set(trial) == {"at", "status"} and trial["status"] in (429, 502, 503, 504))
                    continue
                require(set(trial) == {"at", "status", "answer"})
                check_answer(trial["answer"], role)
                if trial["answer"].get("reply"):
                    require(index == len(attempts)-1)
                    first += index == 0
                    passed += 1
            retries += len(attempts)-1
            tables += any(a.get("answer", {}).get("table") for a in attempts)
        summary[rid] = {"questions":len(samples), "first_pass":first, "answered":passed,
                        "retries":retries, "with_tables":tables}
    return summary


def capture(client, cases, snapshots, retry=False):
    report = {"format":FORMAT, "cases":{}}
    for rid, case in cases.items():
        url = f"/api/agent/applications/release/{case['scene_id']}/{rid}"
        context = client.get(url+"/context").raise_for_status().json()
        require(context.get("model") and context["html_sha256"] == case["html_sha256"]
                and context["scene_revision"] == case["scene_revision"])
        pairs = prompt_list(snapshots[rid])
        require([(r["id"], q) for r in context["roles"] for q in r["questions"]] ==
                [(r["id"], q) for r, q in pairs])
        item = {k:case[k] for k in ("scene_id", "scene_revision", "html_sha256")}
        item["samples"] = []
        report["cases"][rid] = item
        for role, question in pairs:
            attempts = []
            item["samples"].append({"role_id":role["id"], "question":question, "attempts":attempts})
            body = {"html_sha256":context["html_sha256"], "role":role["id"], "question":question}
            for index in range(2 if retry else 1):
                if index:
                    time.sleep(1)
                now = datetime.now(timezone.utc).isoformat()
                response = client.post(url+"/questions", json=body)
                trial = {"at":now, "status":response.status_code}
                attempts.append(trial)
                print(rid, role["id"], len(item["samples"]), index+1, response.status_code, flush=True)
                if response.status_code == 200:
                    trial["answer"] = response.json()
                    check_answer(trial["answer"], role)
                    if trial["answer"]["reply"]:
                        break
                elif response.status_code not in (429, 502, 503, 504):
                    raise ValueError(f"问答服务返回 {response.status_code}")
    return report


def main():
    import httpx
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]/"scripts"))
    from public_delivery import config
    from verify_delivery import public_text, read_case, read_zip, verify_case

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--report", type=Path, required=True)
    parser.add_argument("--retry-once", action="store_true", help="Retry missing interpretations and transient errors once")
    parser.add_argument("runs", nargs="+")
    args = parser.parse_args()
    require(not args.report.exists() and not args.report.is_symlink())
    cases, snapshots = {}, {}
    for rid in args.runs:
        require(re.fullmatch(r"[a-zA-Z0-9_-]+", rid) and rid not in cases)
        matches = list(args.root.glob("*/"+rid))
        require(len(matches) == 1 and not matches[0].is_symlink() and not matches[0].parent.is_symlink())
        files = read_case(matches[0])
        case = verify_case(files)
        require(case["run_id"] == rid and case["scene_id"] == matches[0].parent.name)
        cases[rid] = case
        snapshots[rid] = json.loads(read_zip(files["source.zip"])["data/snapshot.json"])
    env = config()
    origin = env.get("APP_PUBLIC_ORIGIN") or "http://127.0.0.1:"+env.get("WEB_PORT","15173")
    auth = (env["DEMO_USERNAME"], env["DEMO_PASSWORD"]) if env.get("DEMO_PASSWORD") else None
    with httpx.Client(base_url=origin, auth=auth, trust_env=False, timeout=80) as client:
        report = capture(client, cases, snapshots, args.retry_once)
    summary = check_capture(report, cases, snapshots)
    data = (json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False)+"\n").encode()
    public_text(data, FILE)
    with args.report.open("xb") as target:
        target.write(data)
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
