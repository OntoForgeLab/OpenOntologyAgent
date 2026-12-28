"""Shared expectations for HTTP clients and the workbench browser."""
import json
from pathlib import Path
import re

from playwright.sync_api import expect


EXPECTED = json.loads(Path(__file__).with_name("snapshots.json").read_bytes())


def data(client, suffix, method="GET", status=200, **options):
    result = client.request(method, "/api/ontology/" + suffix, **options)
    assert result.status_code == status, (suffix, result.text[:256])
    assert result.headers["content-type"].startswith("application/json")
    return result.json()["data"]


def rpc(client, method, **params):
    response = client.post("/mcp", json={"jsonrpc": "2.0", "id": "check", "method": method, "params": params})
    reply = response.raise_for_status().json()
    assert reply["id"] == "check" and reply["jsonrpc"] == "2.0"
    return reply["result"]


def tool(client, name, **kwargs):
    result = rpc(client, "tools/call", name=name, arguments=kwargs)
    assert not result.get("isError"), result
    return json.loads(result["content"][0]["text"])


def button(page, name):
    # Arco ignores clicks while a previous action is refreshing the page.
    ready = page.locator("button:not(.arco-btn-loading)")
    return page.get_by_role("button", name=name, exact=True).and_(ready)


def exercise_app(page, scene):
    frame = page.frame_locator("iframe")
    if scene == "supply-rubber":
        rows = frame.locator("table:visible tbody tr")
        expect(rows).to_have_count(38)
        button(frame, "跨产品经营").click()
        expect(rows).to_have_count(4)
        assert set(rows.locator("td:nth-child(2)").all_inner_texts()) == {
            "company-3", "company-86", "company-14", "company-31"}
        button(frame, "还原").click()
        expect(rows).to_have_count(38)
    else:
        site, before, after = (("高新体育馆", 43, 33) if scene == "river-relief"
                               else ("临江二库", 81, 58))
        def assigned(value):
            expect(frame.locator("body")).to_contain_text(re.compile(rf"已分配\s*{value}\s*/"))
        assigned(before)
        button(frame, "模拟停用" + site).click()
        assigned(after)
        button(frame, "还原").click()
        assigned(before)
