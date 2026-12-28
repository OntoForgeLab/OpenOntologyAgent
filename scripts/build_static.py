"""Package the trusted app shell with generated JavaScript and a pinned snapshot."""

import argparse
import base64
import hashlib
from html.parser import HTMLParser
import json
from pathlib import Path
import re
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
# Exported apps keep the standalone source bundle layout.
TEMPLATE = ROOT / ("templates" if (ROOT / "templates").is_dir() else "app-baseline") / "static" / "src"
VIEWS = ("operations.js", "dispatch-board.js", "industry-board.js")
VIEW_ASSETS = (*VIEWS, "operations.css")
# Version marker used by offline verifiers to distinguish the old custom-shell behaviour.
CUSTOM_SHELL_SHARED_VIEWS = True
INLINE_SCRIPTS_ONLY = True


def compose_views(read):
    """The application has no module loader, API credentials or network dependency."""
    script = "\n".join(read(name) for name in (*VIEWS, "evidence-workspace.js"))
    return (read("evidence-workspace.css") + "\n" + read("operations.css"),
            '(() => {\n"use strict";\n' + script + "\n})();")


MARKERS = {
    "styles": "<!-- APP_STYLES -->",
    "snapshot": "<!-- APP_SNAPSHOT -->",
    "script": "<!-- APP_SCRIPT -->",
}

# 外部资源仅用于可选样式和字体。脚本全部内嵌。
CDN_HOSTS = "https://cdn.jsdelivr.net https://unpkg.com https://cdnjs.cloudflare.com"
ALLOWED_HOSTS = tuple(host.split("://", 1)[1] for host in CDN_HOSTS.split())

# The shell decides layout and visual language, so it is no longer compared against
# the baseline byte-for-byte. These are the anchors the injected views rely on.
REQUIRED_IDS = ("app-title", "app-description", "filter-bar", "summary", "result-list", "result-detail")
REQUIRED_CLASSES = ("page-header", "workspace")
INLINE_SCRIPT = re.compile(r"<script(?![^>]*\bsrc\s*=)[^>]*>", re.I)
EXTERNAL_REF = re.compile(r"(?:src|href)\s*=\s*[\"'](https?://[^\"']+)", re.I)
CSS_URL = re.compile(r"url\(\s*[\"']?(https?://[^)\"']+)", re.I)

# A generated script can size a control to its intrinsic content, and a <select> with
# many long options will then push the whole desktop page sideways. The platform owns
# this floor, so no supplied shell can break out of the supported desktop viewport.
OVERFLOW_GUARD = """
/* platform overflow floor */
.workspace, .workspace * { min-width: 0; }
.workspace select, .workspace input, .workspace textarea, .workspace button, .workspace img { max-width: 100%; }
.workspace pre, .workspace code { overflow-wrap: anywhere; white-space: pre-wrap; }
"""


class SourceProblem(ValueError):
    def __init__(self, message, target, code):
        super().__init__(message)
        self.target, self.code = target, code


class ShellAnchors(HTMLParser):
    """Check actual element attributes, ignoring comments and embedded text."""
    void = set("area base br col embed hr img input link meta param source track wbr".split())

    def __init__(self):
        super().__init__()
        self.stack = []
        self.ids = []
        self.classes = []
        self.conflict = ""

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        key = attrs.get("id")
        classes = (attrs.get("class") or "").split()
        self.ids.append(key)
        self.classes.extend(classes)
        # The shared view can relocate a header's filter bar. Other record anchors
        # must survive header replacement and the generated list/detail redraws.
        for _, parent, header in self.stack:
            if header and (key in ("summary", "result-list", "result-detail") or "workspace" in classes):
                self.conflict = "请将工作区、统计区和记录区放在 .page-header 外"
            if parent in ("result-list", "result-detail", "filter-bar", "summary") and key in REQUIRED_IDS:
                self.conflict = f"#{key} 不能嵌在会重绘的 #{parent} 中，请将两个容器分开"
        if tag not in self.void:
            self.stack.append((tag, key, "page-header" in classes))

    def handle_endtag(self, tag):
        for i in range(len(self.stack) - 1, -1, -1):
            if self.stack[i][0] == tag:
                self.stack = self.stack[:i]
                break


def check_script(script):
    # Compile as a browser-style classic script. Never evaluate generated source.
    checker = """const {Script} = require('node:vm');
    const source = require('node:fs').readFileSync(0, 'utf8');
    try { new Script(source, {filename:'app.js'}); }
    catch (e) {
      if (!(e instanceof SyntaxError)) throw e;
      const line = Number(e.stack.split('\\n')[0].split(':').pop());
      console.log(JSON.stringify({line, message:e.message}));
    }"""
    try:
        result = subprocess.run(["node", "-e", checker], input=script, encoding="utf-8",
                                capture_output=True, timeout=8, check=True)
    except (OSError, subprocess.SubprocessError) as exc:
        raise SourceProblem("无法运行 Node.js 语法检查，请检查运行环境", "environment", "node") from exc
    if result.stdout:
        issue = json.loads(result.stdout)
        line, message = issue["line"], issue["message"]
        rows = script.splitlines()
        excerpt = rows[line-1].strip()[:140] if line and 0 < line <= len(rows) else ""
        tip = "请检查此行及前一行的括号和语法。"
        if "Illegal break" in message:
            tip = "不能用 break 跳出 forEach 回调。需要提前结束遍历时，将外层 forEach 改为 for...of 并同步修改结束括号。"
        raise SourceProblem(f"src/app.js 第 {line} 行 {message}，代码片段 {excerpt}。{tip}",
                            "implementation", "syntax:" + message[:100])


def shell_problem(shell, css):
    """Why a supplied shell cannot be rendered offline under the pinned policy."""
    if len(shell) < 400:
        return "页面外壳过短，缺少结构"
    for marker in MARKERS.values():
        if shell.count(marker) != 1:
            return f"页面外壳必须各含一个构建标记 {marker}"
    if "<head>" not in shell:
        return "页面外壳缺少裸 <head> 标签，无法注入策略"
    anchors = ShellAnchors()
    anchors.feed(shell)
    anchors.close()
    if anchors.conflict:
        return anchors.conflict
    for element_id in REQUIRED_IDS:
        count = anchors.ids.count(element_id)
        if count != 1:
            return f"页面外壳缺少元素 id={element_id}" if not count else f"页面外壳重复元素 id={element_id}"
    for class_name in REQUIRED_CLASSES:
        if anchors.classes.count(class_name) != 1:
            return f"页面外壳必须恰有一个容器 class={class_name}"
    if re.search(r"<style", shell, re.I) or re.search(r"\sstyle\s*=", shell, re.I):
        return "页面外壳不得内联样式，样式请写入 styles.css"
    if INLINE_SCRIPT.search(shell):
        return "页面外壳不得内联脚本，脚本通过工件注入"
    for source in EXTERNAL_REF.findall(shell) + CSS_URL.findall(css):
        host = source.split("://", 1)[-1].split("/", 1)[0].lower()
        if host not in ALLOWED_HOSTS:
            return f"页面外壳引用了未放行的外部地址 {host}"
    if not css.strip():
        return "styles.css 为空"
    return ""


def script_hash(source):
    digest = base64.b64encode(hashlib.sha256(source.encode()).digest()).decode()
    return f"'sha256-{digest}'"


def render(shell, css, evidence, script, snapshot, *, inline_scripts_only=INLINE_SCRIPTS_ONLY):
    """Reproducible offline rendering. No JavaScript or downloaded Python is executed."""
    if not script.strip() or len(script) > 120_000:
        raise ValueError("app.js is empty or exceeds the source limit")
    if re.search(r"</script", script, re.I) or re.search(r"</style", css, re.I):
        raise ValueError("The app source contains a closing inline tag")
    snapshot_content = json.dumps(snapshot, ensure_ascii=False, allow_nan=False)
    snapshot_content = snapshot_content.replace("<", "\\u003c").replace(">", "\\u003e").replace("&", "\\u0026")
    # Custom shells change layout and styling, not the trusted business behaviour.
    # Pin both the shared views and the generated record-browser script actually emitted.
    scripts = script_hash(script) + (f" {script_hash(evidence)}" if evidence.strip() else "")
    # Offline verification also reconstructs packages built with the previous CSP.
    scripts += f" {script_hash(snapshot_content)}"
    if not inline_scripts_only:
        scripts += f" {CDN_HOSTS}"
    # style-src matches the runtime preview (app/main.py). Styles cannot execute, and a
    # generated script legitimately computes layout, so only script-src stays hashed.
    csp = (
        "default-src 'none'; base-uri 'none'; connect-src 'none'; "
        "form-action 'none'; img-src data:; object-src 'none'; "
        f"script-src {scripts}; "
        f"style-src 'unsafe-inline' {CDN_HOSTS}; font-src {CDN_HOSTS} data:"
    )
    body = f"<script>{script}</script>" + (f"\n<script>{evidence}</script>" if evidence.strip() else "")
    html = shell.replace("<head>", f'<head>\n  <meta http-equiv="Content-Security-Policy" content="{csp}">')
    html = html.replace(MARKERS["styles"], f"<style>{css}</style>")
    html = html.replace(MARKERS["snapshot"], f'<script type="application/json" id="scene-snapshot">{snapshot_content}</script>')
    html = html.replace(MARKERS["script"], body)
    return html


def build(root):
    shell = (root / "src/index.html").read_text(encoding="utf-8")
    app_css = (root / "src/styles.css").read_text(encoding="utf-8")
    problem = shell_problem(shell, app_css)
    if problem:
        raise SourceProblem(problem, "shell", "layout:" + problem[:100])
    script = (root / "src/app.js").read_text(encoding="utf-8")
    check_script(script)
    # Shared views provide the business workspace for both stock and custom shells.
    # The custom shell still controls layout, record markup and the final visual layer.
    styles, views = compose_views(lambda name: (TEMPLATE / name).read_text(encoding="utf-8"))
    # The supplied stylesheet comes last so the chosen visual language wins any
    # collision, while the baseline rules still style the injected business views.
    html = render(shell, styles + "\n" + app_css + "\n" + OVERFLOW_GUARD,
                  views, script,
                  json.loads((root / "data/snapshot.json").read_text(encoding="utf-8")))
    destination = root / "dist" / "index.html"
    destination.parent.mkdir(exist_ok=True)
    destination.write_text(html, encoding="utf-8", newline="\n")
    return {"ok": True, "path": "dist/index.html", "bytes": destination.stat().st_size,
            "sha256": hashlib.sha256(destination.read_bytes()).hexdigest()}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("workspace", type=Path)
    args = parser.parse_args()
    try:
        report = build(args.workspace)
    except SourceProblem as exc:
        print(json.dumps({"ok": False, "error": str(exc), "repair_target": exc.target,
                          "failure_code": exc.code}, ensure_ascii=False))
        return 1
    except (OSError, ValueError) as exc:
        print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False))
        return 1
    print(json.dumps(report, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
