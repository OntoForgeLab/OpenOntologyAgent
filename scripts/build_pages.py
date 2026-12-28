"""Publish the three verified example apps and their replays to a fresh directory."""
import argparse
from html import escape
import json
from pathlib import Path
import shutil
from string import Template
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "evaluation"))
from review_page import review_page  # noqa: E402
from verify_delivery import read_verified_cases, read_zip  # noqa: E402
from offline_replay import trace_id  # noqa: E402

REPO = "https://github.com/OntoForgeLab/OpenOntologyAgent"
PAGES = ROOT / "pages"
SCENES = ("river-relief", "bay-coldchain", "supply-rubber")
COPY = {
    "zh-CN": dict(
        title="用同一份业务本体\n开发和验收应用",
        intro="多个智能体共用同一版本的对象、关系和规则，比较方案、生成网页，再用浏览器逐户核对安置名单。",
        label="开源多智能体工作台", explore="体验三个应用", rules="查看场景规则",
        example="洪灾演练", capacity="安置点容量试算", available="可用床位", reserved="预留",
        disabled="停用", reset="全部恢复", gallery="查看应用与决策回放",
        hint="每个开放的安置点预留 {reserve} 张床。试着停用高新体育馆，看看还剩多少可用床位。",
        summary="这里只算容量。打开完整应用后，可从原始方案开始调整路线和预算。",
        full="打开调度应用",
        note="三个案例均在浏览器本地运行，无需登录或配置模型。调度数据为虚构演练，供应链数据为脱敏教学样例。",
        docs="使用说明", guide="README.zh-CN.md", switch="English", other="en.html",
        launch="打开应用", replay="查看回放", source="应用源码", license="Apache 2.0 许可",
        sample=[
            ("洪灾转移安置", "53 人 · 5 个安置点", "停用高新体育馆，查看哪些家庭需要改道，哪些仍在等待。"),
            ("冷链多仓联调", "24 条运单 · 107 托", "停用临江二库，比较分仓结果、运输费用和剩余库容。"),
            ("橡胶涨价影响分析", "6 个直接下游产品 · 38 家候选企业", "改变原料涨幅，沿产品路径查看受影响的企业如何去重。"),
        ]),
    "en": dict(
        title="Build and test apps with a shared ontology",
        intro="Agents compare plans and build a web app using the same version of business objects, relationships and rules. Browser tests check the results record by record.",
        label="Open source multi-agent workbench", explore="Try three apps", rules="View the rules",
        example="Flood exercise", capacity="Shelter capacity", available="Usable beds", reserved="Reserved",
        disabled="Closed", reset="Reset all", gallery="Apps and decision replays",
        hint="Each open shelter holds {reserve} {unit} in reserve. Switch off Gaoxin Arena to see how many beds remain available.",
        summary="This counts beds only. The full app starts from the original plan and lets you change routes and budgets.",
        full="Open dispatch app (中文)",
        note="No login or API key required. Apps and replays are in Chinese. The dispatch examples use simulated data. The supply chain uses a de-identified teaching dataset.",
        docs="Quickstart", guide="README.md", switch="中文", other="index.html",
        launch="Open app", replay="View replay", source="Source ZIP", license="Apache 2.0 license",
        sample=[
            ("Flood evacuation", "53 people · 5 shelters", "Select 模拟停用高新体育馆 to close the sports center. Placements drop from 43 to 33. Select 还原 to reset."),
            ("Cold-chain dispatch", "24 shipments · 107 pallets", "Select 模拟停用临江二库 to close one warehouse. Assigned pallets drop from 81 to 58. Select 还原 to reset."),
            ("Rubber price impact", "6 downstream products · 38 companies", "Scroll to 候选企业 and select 跨产品经营. Four of 38 companies span multiple products. Select 全部路径 to reset."),
        ]),
}


SHELTER_NAMES = {"H1": "Beiling School", "H2": "Xicheng Hall", "H3": "Gaoxin Arena",
                 "H4": "Donghu Academy", "H5": "Jiangnan Center"}


def capacity_example(archive, lang, strings):
    """Use the verified app's own snapshot. This shows capacity, not an allocation plan."""
    snapshot = json.loads(read_zip(archive)["data/snapshot.json"])
    policy = snapshot["scene"]["delivery"]["dispatch"]
    reserve = policy["reserve"]
    hubs = [o for o in snapshot["objects"] if o["type"] == "hub"]
    beds = [hub["properties"][policy["capacity"]] for hub in hubs]
    rows = []
    for hub, count in zip(hubs, beds, strict=True):
        name = hub["name"] if lang == "zh-CN" else SHELTER_NAMES[hub["id"]]
        if not 0 <= reserve <= count:
            raise ValueError("Invalid shelter reserve")
        usable = count - reserve
        marks = "<i></i>" * usable + '<i class="reserved"></i>' * (count - usable)
        rows.append(f"""
          <label class="shelter">
            <input type="checkbox" role="switch" checked value="{usable}" aria-label="{escape(name)}">
            <span>{escape(name)}</span>
            <span class="beds" aria-hidden="true">{marks}</span>
            <span class="count">{usable}</span>
          </label>""")
    return dict(shelters="".join(rows), total=sum(beds), slots=max(beds),
                usable=sum(beds) - reserve * len(beds),
                hint=strings["hint"].format(reserve=reserve, unit="bed" if reserve == 1 else "beds"))


def build(out):
    examples = ROOT / "examples"
    # Validate the archived files before publishing. Only named assets may reach Pages.
    viewer = review_page(examples)
    cases = {c["scene_id"]: (c, files) for c, files in read_verified_cases(examples)}
    if set(cases) != set(SCENES):
        raise ValueError("The gallery and the verified examples must agree")
    out.mkdir(parents=True, exist_ok=False)
    shutil.copyfile(ROOT / "web/public/brand.svg", out / "brand.svg")
    shutil.copyfile(PAGES / "style.css", out / "style.css")
    shutil.copyfile(PAGES / "capacity.js", out / "capacity.js")
    for scene in SCENES:
        case, files = cases[scene]
        base = f"{scene}/{case['run_id']}/"
        folder = out / scene
        folder.mkdir()
        for name in ("index.html", "source.zip", "replay.json", "test-report.json", "run-manifest.json"):
            (folder / name).write_bytes(files[name])
        shutil.copyfile(PAGES / f"{scene}.jpg", folder / "preview.jpg")
        viewer = viewer.replace(f'href="{base}', f'href="{scene}/')
    viewer = viewer.replace('href="#cases"', 'href="./index.html"')
    (out / "replays.html").write_text(viewer, encoding="utf-8")
    home = Template((PAGES / "index.html").read_text(encoding="utf-8"))
    for lang, strings in COPY.items():
        cards = []
        for scene, (title, measure, hint) in zip(SCENES, strings["sample"], strict=True):
            anchor = trace_id(cases[scene][0])
            cards.append(f"""
      <article>
        <a class="image" href="{scene}/index.html" tabindex="-1" aria-hidden="true">
          <img width="1056" height="640" src="{scene}/preview.jpg" alt="">
        </a>
        <div class="copy">
          <small>{escape(measure)}</small>
          <h2><a href="{scene}/index.html">{escape(title)}</a></h2>
          <p>{escape(hint)}</p>
          <div class="links">
            <a class="primary" href="{scene}/index.html">{strings['launch']} <span aria-hidden="true">→</span></a>
            <a href="replays.html#{anchor}">{strings['replay']}</a>
            <a href="{scene}/source.zip" download>{strings['source']}</a>
          </div>
        </div>
      </article>""")
        name = "index.html" if lang == "zh-CN" else "en.html"
        example = capacity_example(cases["river-relief"][1]["source.zip"], lang, strings)
        (out / name).write_text(home.substitute(strings, lang=lang, cards="".join(cards), repo=REPO, **example),
                                encoding="utf-8")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    build(parser.parse_args().output)
