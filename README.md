# OpenOntologyAgent

**[Try three live apps](https://ontoforgelab.github.io/OpenOntologyAgent/en.html)** · [中文说明](README.zh-CN.md) · [How it works](#how-a-run-works) · [Roadmap](ROADMAP.md) · [Apache 2.0](LICENSE)

OpenOntologyAgent is an open source workbench where agents use a shared domain ontology to compare plans, build interactive web apps and test the results in a browser. Each run pins the objects, relationships and rules to a specific version, so you can trace a number on the screen back to the records behind it.

## Why do 48 beds leave room for only 43 people?

In a simulated flood, 53 people need shelter. Five shelters have 48 beds, but [the rules](data/scene-packages/river-relief.json#L64-L90) reserve one at each site. [Switch off Gaoxin Arena in the English demo](https://ontoforgelab.github.io/OpenOntologyAgent/en.html) and capacity drops from 43 to 33.

Now [open the full app](https://ontoforgelab.github.io/OpenOntologyAgent/river-relief/) and select **模拟停用高新体育馆**. Household F13 moves from the arena to Beiling School. Household F06, originally assigned to the school, goes on the waiting list. To explain the change, follow the links between households, routes and shelters.

[![Browser walkthrough of the evacuation app. Closing a shelter changes placements from 43 to 33.](docs/assets/evacuation.gif)](https://ontoforgelab.github.io/OpenOntologyAgent/river-relief/)

| Question | Where to look |
| --- | --- |
| Which households can share a shelter? | The [scene](data/scene-packages/river-relief.json) defines objects and links. The [dispatch function](ontology/functions/dispatch.py) checks routes, capacity and budget while keeping families together. |
| Why did the agents recommend this plan? | In the [replay](https://ontoforgelab.github.io/OpenOntologyAgent/replays.html#replay-run-6634e400834f), event 154 shows both proposals and event 155 records the decision. |
| What if the total is right but a family goes to the wrong shelter? | The [browser test](scripts/test_static.py#L140-L235) reads the assignments, recomputes totals using the source data and checks each initial assignment against the selected plan. |

Trying a change in the browser leaves the archived plan intact. In the workbench, you can start a new run with revised constraints.

## Try a finished app

The demos run in your browser without a login or API key. The [English walkthrough](https://ontoforgelab.github.io/OpenOntologyAgent/en.html) gives the exact Chinese controls to select. To explore offline, download the repository and open the `index.html` in any example folder.

| Live app | Try this | Offline files |
| --- | --- | --- |
| [Flood evacuation](https://ontoforgelab.github.io/OpenOntologyAgent/river-relief/) | Select **模拟停用高新体育馆**. Placements drop from 43 to 33. | [Evacuation](examples/river-relief/run-6634e400834f/) |
| [Cold-chain dispatch](https://ontoforgelab.github.io/OpenOntologyAgent/bay-coldchain/) | Select **模拟停用临江二库**. Assigned pallets drop from 81 to 58. | [Cold chain](examples/bay-coldchain/run-30d7d9ff434c/) |
| [Rubber price impact](https://ontoforgelab.github.io/OpenOntologyAgent/supply-rubber/) | Select **跨产品经营**. See the four companies linked to multiple products. | [Supply chain](examples/supply-rubber/run-6f818d42ea34/) |

Each directory includes the app, its source ZIP, a message-level replay, a browser test report and a manifest. The replays use the same anonymous labels (模型 A–D) across all three examples and share this release’s runtime fingerprint. To check them and generate a local replay viewer, run these commands once from the repository root with Python 3.12.

```bash
python3 evaluation/verify_delivery.py examples --require-current
python3 evaluation/review_page.py examples
```

Open the generated `examples/index.html` to view the replays offline. Pause, resume and decision inputs in these examples were submitted by automation.

## Run the workbench

[View the workbench](docs/assets/workbench.png). Use the language switch to change the portal, login, navigation, search and example controls to English. The sample apps, recorded messages and some detailed settings remain in Chinese.

### Docker

Install Docker with BuildKit. Edit `.env` to set your own login (`DEMO_USERNAME` and `DEMO_PASSWORD`). For new runs and model-assisted questions, configure `MODEL_BASE_URL`, `MODEL_NAME` and `MODEL_API_KEY` for an OpenAI-compatible chat endpoint reachable from the container.

```bash
git clone https://github.com/OntoForgeLab/OpenOntologyAgent.git
cd OpenOntologyAgent
cp .env.example .env
# Edit .env before starting the workbench.
docker build -f deploy/Dockerfile -t open-ontology-agent:local .
docker run --name open-ontology-agent --env-file .env \
  -e WORKBENCH_INIT_EMPTY=1 -p 127.0.0.1:7100:7100 \
  -v open-ontology-data:/opt/workbench/data/workbench open-ontology-agent:local
```

Visit [localhost:7100](http://127.0.0.1:7100/). The initialization flag allows a new empty volume on first start. Reuse the same volume to keep tasks and local model settings. To restart this container, run `docker start open-ontology-agent`.

### From source

Use Python 3.12, Node.js 22.12+ and Bash. Both backend services use Python and SQLite. Node.js runs the web toolchain, Cube compiler and JavaScript syntax checks. From the repository root, install the dependencies and configure a local `.env` as above.

```bash
python3.12 -m venv .venv
.venv/bin/python -m pip install -r agents/requirements.txt
.venv/bin/python -m playwright install chromium
(cd web && npm ci)
(cd ontology/semantic-runtime && npm ci)
python3.12 -m venv ontology/semantic-runtime/.venv
ontology/semantic-runtime/.venv/bin/python -m pip install -r ontology/semantic-runtime/requirements.lock
npm run dev
```

Open [localhost:15173](http://127.0.0.1:15173/). Select **总览** to explore examples, or **新建协作** to start a task. Run `npm test` for the test suite, `npm run build` to build the web UI and `npm run test:e2e` for [browser regression tests](tests/regression/) with a local model fixture.

## How a run works

![A2A coordinates role tasks. MCP tools query the Python ontology service, write code and run browser checks.](docs/assets/architecture-en.svg)

1. **Bind the data.** The [Python ontology service](ontology/) resolves the selected [scene](data/scene-packages/) to a snapshot of objects, relationships, metrics and versioned functions.
2. **Plan and delegate.** A [Python coordinator](agents/app/delivery_runtime.py) assigns tasks over A2A. Roles read versioned outputs from earlier steps and use MCP tools to query data, write code and run checks.
3. **Review decisions.** Compare competing proposals, request a vote or choose a plan yourself. A run can pause, resume or repeat a dependency chain.
4. **Build and verify.** Generated HTML, CSS and JavaScript use [shared components](templates/). The [browser checks](scripts/test_static.py) exercise supported interactions and compare results with domain calculations. New interaction types may require additional components and tests.

The [React UI](web/) shows dependencies, tool calls, artifacts and decisions. See the Chinese [usage guide](docs/使用说明.md), [technical design](docs/技术设计.md) and [deployment guide](docs/部署说明.md) for model routing, exports and coordinator/worker deployment.

## Data and credentials

Keep credentials in local configuration. Model requests can include task text and domain records. Inspect exported replays and snapshots before sharing them. Run generated code in a trusted environment with appropriate isolation.

The dispatch examples use simulated data. The supply-chain example uses a de-identified teaching dataset from [OpenSPG/KAG](https://github.com/OpenSPG/KAG/tree/e162ce1884ae9f5d7357091f18be9d2d722c5834/kag/examples/supplychain/builder/data). Other scene packages list their public sources in the [scene definitions](data/scene-packages/).

## License

[Apache License 2.0](LICENSE). See [NOTICE](NOTICE) and the bundled [Apache Ossie notices](ontology/semantic-runtime/ossie/NOTICE).
