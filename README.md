# Annotation（书注）

Annotation 是一个教材驱动的 AI 学习文档生成练习项目：上传 PDF，经来源解析、Learning Blueprint、内容生成与质量检查，生成面向自学者的在线交互学习文档。

## 快速开始

需要 Python 3.12+、uv、Node.js 和 npm。以下命令适用于已安装这些工具的 Windows、Linux 与 macOS；在仓库根目录执行。

启动后端：

```sh
uv sync --extra dev
uv run python -c "from pathlib import Path; p=Path('.env'); p.exists() or p.write_bytes(Path('.env.example').read_bytes())"
uv run uvicorn annotation.main:app --reload --app-dir src
```

另开终端启动 VitePress 页面：

```sh
cd web
npm ci
npm run dev
```

打开终端给出的前端地址（默认 `http://127.0.0.1:5173`）。后端默认 `http://127.0.0.1:8000`，接口文档为 `/docs`。
在页面上传教材 PDF（上限 50 MiB），选择教材后显式开始生成。新安装的文档库为空。
仅本地开发需要自动注册 `books/*.pdf` 时，在 `.env` 中显式设置 `ANNOTATION_DEV_SEED_BOOK=true`。

`.env.example` 默认选择 `MODEL_PROFILE=offline`，用于确定性演示和回归。真实试跑需设置 `MODEL_PROFILE=live`、`MODEL_PROVIDER`、`MODEL_NAME`、`MODEL_API_KEY`；密钥仅保存在本地。
完整配置见 [.env.example](.env.example)，离线与真实模型边界见 [MOCK_STRATEGY.md](MOCK_STRATEGY.md)。

运行检查：

```sh
uv run --extra dev python -m pytest -q --tb=no -rf
cd web
npm test
npm run build
```

需要手动使用虚拟环境时，Windows 对应 `.venv/Scripts/python.exe`，Linux/macOS 对应 `.venv/bin/python`；上面的 `uv run` 命令无需区分平台。

## 运维与设计

后端采用 FastAPI、Pydantic 与 LangGraph，前端采用 VitePress、Vue 和 TypeScript；教材来源保留页/块级 `source_ref`，学习页面按 Document IR 渲染。

SQLite `runs` 是运行状态与进度的唯一权威；运行目录的 `run-info.json` 和 `README.md` 是可重建投影，LangGraph 检查点负责执行恢复。
结果、完整审核轨迹与检查点保存在 `storage/`。运行失败仍保留诊断；停止与续跑由显式操作触发，续跑沿用原 `run_id`。
`at_risk` 表示需要人工核查，`blocked` 表示正文不可呈现。离线 fixture 通过同样的结构与来源校验，并禁止发布正式文档。

常用接口：

| 接口 | 用途 |
| --- | --- |
| `GET /api/library` | 读取教材和已保存文档 |
| `POST /api/books` | 上传 PDF，multipart 字段 `file` |
| `POST /api/runs` | 生成；`async_run=true` 可异步执行 |
| `GET /api/runs/{run_id}` | 读取运行、进度与工件索引 |
| `POST /api/runs/{run_id}/stop`、`/resume` | 停止或续跑 |
| `GET /api/runs/{run_id}/artifacts/{kind}` | 读取 `fact_check` 或 `interactive_component` 完整审核工件 |
| `GET /api/documents/{document_id}` | 读取保存的学习文档 |
| `GET /api/source-search` | 搜索工作流已持久化的教材索引 |

读取文档库、已存文档和运行记录不会触发模型生成。上传同一 PDF 按 SHA-256 去重。
生成前可选择通用或数学学科包；`POST /api/runs` 的 `prompt_profile` 与 [学科包说明](src/annotation/prompt_layers/README.md) 对应。

`WORKFLOW_MAX_WORKERS` 控制阶段内并发（1–8，默认 2）。输入预算使用固定 `o200k_base` 参考分词器，首次使用可能下载编码资源；实际消耗以模型 API 的 usage 为准。
`WEB_SEARCH_ENABLED` 统一控制外部搜索；`FACT_CHECK_WEB_ENABLED` 已弃用，仅在前者未配置时作为兼容回退。
可选向量检索需要 `uv sync --extra rag`；本地嵌入另加 `--extra rag-local-embeddings`。模型、密钥、路径与预算均在 `.env.example` 中说明。

存储检查与按运行归档：

```sh
uv run python -m annotation.storage_cli stats
uv run python -m annotation.storage_cli read "<工件 JSON 路径>"
uv run python -m annotation.storage_cli archive-execution --run-id "<完整 run_id>"
```

归档命令默认预览；停止后端、确认预览后追加 `--apply` 才执行。通过进程环境变量 `ANNOTATION_STORAGE_DIR` 可指定独立存储根目录。
`books/`、`storage/`、根目录 `docs/`、`tasks/`、`documents/` 和 `results/` 为本地资料与运行产物，不入库；`web/docs/` 是已入库的 VitePress 源码。

检索评估入口为 `python scripts/evaluate_retrieval.py --help`，Token 审计为 `python scripts/calibrate_token_estimation.py <调用日志>`。
OmniDocBench 工具统一位于 `scripts/benchmarks/`：`download_omnidocbench.py`、`evaluate_omnidocbench_full.py`、`evaluate_formula_dataset.py`、`prepare_omnidocbench_predictions.py`、`make_omnidocbench_subset.py`、`official_text_metrics_existing.py`、`summarize_partial_evaluation.py`。
这些基准需要相应的本地数据与可选解析/指标依赖。

更详细的流程、预算和历史评估已移至 `docs/maintenance-operations-design.md`，内容 Agent 设计笔记位于 `docs/maintenance-content-agent-notes.md`（均为本地文档，未入库）。
当前可执行事项见 [TODO.md](TODO.md)。
