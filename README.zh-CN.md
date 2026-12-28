# OpenOntologyAgent

**[在线体验](https://ontoforgelab.github.io/OpenOntologyAgent/)** · [English](README.md) · [使用说明](docs/使用说明.md) · [技术设计](docs/技术设计.md) · [部署说明](docs/部署说明.md) · [路线图](ROADMAP.md#中文)

OpenOntologyAgent 是一套开源多智能体研发工作台。给它一个业务需求和一份领域本体，多个智能体就能比较方案、生成交互式网页，并在浏览器里核对业务结果。每次运行都固定对象、关系和规则的版本，方便从页面上的一个数字追溯到原始记录。

## 48 张床，为什么只能分配 43 张？

在这场虚构的洪灾演练中，53 人需要转移。5 个安置点共有 48 张床，[规则](data/scene-packages/river-relief.json#L64-L90)要求每处预留 1 张。[试着关闭高新体育馆](https://ontoforgelab.github.io/OpenOntologyAgent/)，可用床位会从 43 张降到 33 张。

再[打开完整调度应用](https://ontoforgelab.github.io/OpenOntologyAgent/river-relief/)，点击「模拟停用高新体育馆」。原定去体育馆的 F13 一家改去北岭中学，原定去中学的 F06 一家却要等待。要解释这个变化，需要沿着家庭、线路和安置点的关系，逐户核对人数、时限和通行条件。

[![洪灾转移应用操作实录。停用高新体育馆，已安置人数从 43 人降到 33 人。](docs/assets/evacuation.gif)](https://ontoforgelab.github.io/OpenOntologyAgent/river-relief/)

| 业务问题 | 从哪里核对 |
| --- | --- |
| 哪些家庭能去同一个安置点？ | [场景定义](data/scene-packages/river-relief.json)记录对象和关系，[调度函数](ontology/functions/dispatch.py)检查整户同行、路线、容量和预算。 |
| 智能体为什么推荐这份名单？ | [运行回放](https://ontoforgelab.github.io/OpenOntologyAgent/replays.html#replay-run-6634e400834f)的第 154 条事件列出两份提案，第 155 条记录选择依据。 |
| 总人数对了，但个别家庭的去向错了呢？ | [浏览器验收](scripts/test_static.py#L140-L235)从页面读取每户去向，按原始记录复算，再将初始名单与确认的方案逐户比对。 |

网页试算只改变浏览器里的临时方案，不会修改已交付的记录。完整工作台可基于新的条件另起一次运行。

## 先体验三个应用

点击场景名称即可运行，无需登录或配置模型。离线使用时，下载并解压仓库，双击示例目录里的 `index.html`。

| 在线体验 | 可以试试 | 离线文件 |
| --- | --- | --- |
| [澜江洪灾跨区转移](https://ontoforgelab.github.io/OpenOntologyAgent/river-relief/) | 停用高新体育馆，查看 10 名新增待安置人员的家庭名单。 | [洪灾示例](examples/river-relief/run-6634e400834f/) |
| [海湾港冷链多仓联调](https://ontoforgelab.github.io/OpenOntologyAgent/bay-coldchain/) | 停用临江二库，核对已分配量如何从 81 托变为 58 托。 | [冷链示例](examples/bay-coldchain/run-30d7d9ff434c/) |
| [顺丁橡胶涨价影响分析](https://ontoforgelab.github.io/OpenOntologyAgent/supply-rubber/) | 点「跨产品经营」，从 38 家候选企业中筛出关联多个产品的 4 家。 | [供应链示例](examples/supply-rubber/run-6f818d42ea34/) |

同一目录还包含应用源码、完整消息回放、浏览器验收报告和文件清单。三份回放统一用“模型 A”到“模型 D”代指不同的模型配置，运行源码指纹与本版一致。安装 Python 3.12 后，可在项目根目录校验示例并生成离线导览。

```bash
python3 evaluation/verify_delivery.py examples --require-current
python3 evaluation/review_page.py examples
```

打开生成的 `examples/index.html` 即可离线查看回放。示例中的暂停、恢复和裁决输入由验收脚本提交。

## 启动工作台

[查看工作台截图](docs/assets/workbench.png)。门户、登录、导航、搜索、新建协作和案例入口支持中英文切换，浏览器会记住选择。示例应用、回放正文和部分详细设置仍为中文。

安装 Docker 后执行以下命令。首次启动前编辑 `.env`，设置登录名 `DEMO_USERNAME` 和密码 `DEMO_PASSWORD`。新建研发任务或使用智能问答时，还要配置容器可访问的模型地址、模型名及密钥。

```bash
git clone https://github.com/OntoForgeLab/OpenOntologyAgent.git
cd OpenOntologyAgent
cp .env.example .env
# 编辑 .env 后继续
docker build -f deploy/Dockerfile -t open-ontology-agent:local .
docker run --name open-ontology-agent --env-file .env \
  -e WORKBENCH_INIT_EMPTY=1 -p 127.0.0.1:7100:7100 \
  -v open-ontology-data:/opt/workbench/data/workbench open-ontology-agent:local
```

打开 [工作台](http://127.0.0.1:7100/)，登录后从「总览」查看示例，或点击「新建协作」。空卷初始化后保留同一数据卷，再次启动已有容器可执行 `docker start open-ontology-agent`。

从源码运行请按[本地启动说明](docs/部署说明.md#本地启动)安装依赖，执行 `npm run dev` 后访问 [本地开发地址](http://127.0.0.1:15173/)。`npm test` 运行自动化测试，`npm run build` 构建前端，`npm run test:e2e` 使用固定模型响应运行[浏览器端到端测试](tests/regression/)。

## 一次研发任务如何完成

![工作台通过协调器分派 A2A 任务，智能体通过 MCP 查询本体、构建和验收应用。](docs/assets/architecture.svg)

1. [Python 本体服务](ontology/)根据[场景定义](data/scene-packages/)锁定对象、关系、指标、数据和核验函数版本。
2. [Python 协调器](agents/app/delivery_runtime.py)通过 A2A 派发任务。角色读取上游产物，通过 MCP 调用查询、写入、构建和测试工具。
3. 出现方案分歧时，在[工作台](web/)比较指标，选择人工裁决、三票表决或按架构师建议处理。运行中可以暂停、恢复和按依赖重做。
4. 模型生成的页面和交互代码与[通用组件](templates/)共同构建离线应用。[浏览器验收](scripts/test_static.py)检查已支持的交互并核对业务计算。新的交互类型可能需要补充组件和测试。

## 数据与许可

洪灾和冷链场景采用虚构演练数据。橡胶场景采用 [OpenSPG/KAG 公开脱敏教学样例](https://github.com/OpenSPG/KAG/tree/e162ce1884ae9f5d7357091f18be9d2d722c5834/kag/examples/supplychain/builder/data)，其他场景在[配置文件](data/scene-packages/)中列出公开资料来源。

请将模型密钥和工作库留在本地。模型请求可能包含需求和业务数据，分享回放及快照前请核对内容。建议在隔离环境中运行生成的代码。

项目采用 [Apache License 2.0](LICENSE)。第三方组件声明见 [NOTICE](NOTICE) 及 [Apache Ossie 说明](ontology/semantic-runtime/ossie/NOTICE)。
