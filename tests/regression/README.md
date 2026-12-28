# 工作台端到端回归

按[部署说明](../../docs/部署说明.md#本地启动)安装 Python、Node.js、Cube 和 Chromium 依赖。在仓库根目录运行以下命令。

```bash
npm test
npm run test:e2e
python3 evaluation/verify_delivery.py examples --require-current
```

- `npm test` 覆盖[本体服务](../../ontology/tests/)、[智能体服务](../../agents/tests/)、导出与校验脚本、前端单元测试和 TypeScript 类型检查。
- `npm run test:e2e` 在临时目录建立 SQLite 工作库，自动启动两个 Python 服务、Cube 编译器、工作台和本地模拟模型。浏览器连接本机临时端口，无需填写模型密钥。结束时停止测试服务。
- `verify_delivery.py` 单独核对 [examples](../../examples/) 中真实生成的应用、源码、消息级回放及验收报告。`--require-current` 还会比较运行源码指纹。三个案例的运行编号见[回放索引](../../docs/使用说明.md#示例回放索引)。

## 测试覆盖

| 测试 | 检查内容 |
| --- | --- |
| [本体 API 和 MCP](test_ontology.py) | 对象、关系、11 个指标、6 个本体工具、版本发布、导入导出、幂等命令与重启后读回 |
| [工作台](test_workbench.py) | 登录与退出、场景和函数编辑、角色与团队、模型路由、从案例发起任务 |
| [任务交付](test_workflow.py) | 三次新建任务、A2A 交接、暂停与恢复、裁决、重做、取消、模型预览、依赖图、回放导入与源码下载 |

[模拟模型](local_model.py)按请求类型返回[固定输入](fixtures/)。每次测试重新取数、校验方案、构建网页并运行浏览器验收。输入与随版本更新的公开示例分开保存，以便对照[预期的场景版本、业务摘要和网页 SHA-256](snapshots.json)。测试耗时和通过率不能用于评估在线模型。

| 场景 | 验证操作 |
| --- | --- |
| 洪灾 | 53 人需要转移。停用高新体育馆后安置人数从 43 降到 33，还原后回到 43。 |
| 冷链 | 停用临江二库，已分配量从 81 托降至 58 托，再还原。 |
| 橡胶 | 从 38 家候选企业中筛出跨产品经营的 4 家，逐一核对企业标识。 |

终端会输出临时目录路径。其中 `http.json` 汇总本体和智能体服务返回成功状态码的接口。详见[本体路由](ontology_routes.txt)、[智能体路由](agent_routes.txt)和[工作台功能清单](../../docs/功能盘点.md)。
