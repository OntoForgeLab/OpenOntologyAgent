import json
import re
from pathlib import Path
from urllib.parse import urlparse

import pytest
from playwright.sync_api import sync_playwright

from stack import workbench


class RouteReport:
    """Record successful requests by route template, without headers, IDs or bodies."""
    def __init__(self):
        self.expected = {}
        self.observed = {}
        for service in ("ontology", "agent"):
            path = Path(__file__).with_name(service + "_routes.txt")
            self.expected[service] = {
                name: re.compile("/".join("[^/]+" if part.startswith("{") else re.escape(part)
                                          for part in name.split("/")))
                for name in path.read_text().splitlines()
            }
            self.observed[service] = set()

    def record(self, service, method, path, status):
        if 200 <= status < 300:
            for name, pattern in self.expected[service].items():
                if pattern.fullmatch(method + " " + path):
                    self.observed[service].add(name)
                    break

    def browser_response(self, response):
        path = urlparse(response.url).path
        service = "ontology" if path.startswith("/api/ontology/") else "agent"
        self.record(service, response.request.method, path, response.status)

    def summary(self):
        return {key: {"observed": sorted(value), "unobserved": sorted(self.expected[key].keys() - value)}
                for key, value in self.observed.items()}


@pytest.fixture(scope="session")
def lab(tmp_path_factory):
    root = tmp_path_factory.mktemp("workbench")
    print("Private regression workspace:", root, flush=True)
    with workbench(root) as server:
        server.routes = RouteReport()
        for key, client in (("ontology", server.onto), ("agent", server.api)):
            client.event_hooks["response"].append(
                lambda r, service=key: server.routes.record(service, r.request.method, r.url.path, r.status_code))
        try:
            yield server
        finally:
            report = server.routes.summary()
            (root / "http.json").write_text(json.dumps(report, indent=2) + "\n")
            print()
            for key, results in report.items():
                print(f"{key}: {len(results['observed'])}/{len(server.routes.expected[key])} routes with 2xx")


@pytest.fixture(scope="session")
def chromium(lab):
    with sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=lab.chrome, headless=True, chromium_sandbox=True)
        try:
            yield browser
        finally:
            browser.close()


@pytest.fixture
def browser_page(lab, chromium):
    context = chromium.new_context(locale="zh-CN", viewport={"width": 1480, "height": 940})
    context.route("**/*", lambda route: route.continue_()
                  if urlparse(route.request.url).hostname == "127.0.0.1" else route.abort())
    page = context.new_page()
    page.on("response", lab.routes.browser_response)
    page.set_default_timeout(12000)
    errors = []
    page.on("pageerror", lambda error: errors.append(str(error)))
    try:
        yield page
    finally:
        context.close()
    assert not errors, errors


def login(page, lab, target="workspace"):
    page.goto(lab.web + "/#" + target)
    page.locator("#login-username").fill(lab.auth[0])
    page.locator("#login-password").fill(lab.auth[1])
    page.locator(".login-submit").click()
    page.wait_for_url(lab.web + "/#" + target)
    page.get_by_role("button", name="退出登录", exact=True).wait_for()


@pytest.fixture
def page(browser_page, lab):
    login(browser_page, lab)
    return browser_page
