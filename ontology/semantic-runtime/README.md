# 本体指标编译运行时

本体服务从业务元数据构建 OSI 模型，使用 Apache Ossie 将模型转换为 Cube 定义，再由 Cube 1.8.7 编译查询。转换器的来源版本见 `upstream.lock`，许可证与声明见 [ossie/](ossie/)。

使用 Node.js 20 以上版本、Python 3.12 和 uv 安装编译运行时。

```sh
npm ci --no-audit --no-fund
uv venv --python 3.12 .venv
uv pip install --python .venv/bin/python -r requirements.lock
```

把 `ONTOLOGY_CUBE_COMMAND` 指向本目录 `run.sh` 的绝对路径，并配置 `WORKBENCH_DB` 为 SQLite 文件路径。指标响应的 `engine` 字段会显示 `cube`。Python 本体服务按发布快照和明确的对象关系选择主键集合，将去重后的明细放进独立的 SQLite 内存数据库，再执行编译后的 SQL。换一条关系或数据版本会重新选择明细。

未配置编译命令时，本机开发仍可用 Python 聚合。工作台默认使用 Cube 与 SQLite 路径。
