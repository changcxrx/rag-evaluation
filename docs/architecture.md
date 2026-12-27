# 独立 RAG 评测平台（rag-evaluation-platform）总体架构设计

> 阶段：P0（分析与设计）
> 状态：待审核，本阶段不修改 `cmcc_ragflow` 任何代码
> 依据：《cmcc_ragflow 评测模块耦合检查报告》+ 对 `/root/code/cmcc_ragflow` 源码与运行态的二次复核
> 日期：2026-12-04

---

## 1. 文档目的与范围

本文回答 P0 的十个问题，并给出独立评测平台的整体架构、工程结构、模块边界、核心流程、技术选型、测试方案和分阶段任务。配套文档：

| 文档 | 内容 |
|---|---|
| `docs/api-contract.md` | 统一 RAG Target API 契约、版本管理、适配器、平台 API |
| `docs/database-design.md` | 独立数据库模型、DDL、索引、加密与保留策略 |
| `docs/migration-plan.md` | 现有评测数据迁移、校验、切换与回滚 |
| `docs/deployment.md` | Docker Compose、环境变量、网络与安全、运维 |

**P0 不做的事**：不创建可运行服务、不改 `cmcc_ragflow`、不迁移数据、不重启容器、不删除任何资源。

---

## 2. P0 结论：十个问题的直接回答

### Q1. 现有评测模块中哪些代码可以直接迁移？

**可以直接迁移（保持语义不变）**

| 资产 | 位置 | 说明 |
|---|---|---|
| 领域契约 | `rag/eval/contracts.py` | 纯 stdlib dataclass，直接成为 `eval_core.contracts` |
| 指标注册表 | `rag/eval/metric_registry.py` | 指标元数据、适用条件、构造 DeepEval 对象（懒加载） |
| DeepEval 适配 | `rag/eval/deepeval_adapter.py` | Golden → `LLMTestCase`、逐指标隔离 |
| 领域评估器 | `rag/eval/evaluators/*` | `key_facts`、`evidence_groups`、`expected_behavior`、检索排名指标，全部纯 Python |
| Judge | `rag/eval/judge/*` | OpenAI 兼容 Judge、Mock Judge、遥测关闭 |
| 性能统计 | `rag/eval/performance.py` | 8 项性能指标与“超时未知”语义，直接复用 |
| Golden 解析 | `api/utils/eval_golden_parser.py` | JSONL/JSON/CSV、50MB/20000 条上限、字段校验，纯函数 |
| Worker 传输与协议 | `rag_eval_worker/worker/protocol.py`、`streams.py` | Redis Streams、ACK/XAUTOCLAIM/DLQ、schema v1 |
| Worker 执行骨架 | `rag_eval_worker/worker/engine.py`、`runner.py`、`main.py` | 两阶段执行、心跳、重试；仅替换执行器客户端 |
| 前端页面与组件 | `web/src/features/eval-center/**` | 概览、数据集、Run、报告、对比、质量/证据/性能组件 |
| 测试夹具 | `test/unit_test/rag/eval/*`、`test/unit_test/api/utils/test_eval_golden_parser.py` | 契约、指标、性能、适配器测试 |

**不能直接迁移（必须重写或删除）**

| 资产 | 原因 |
|---|---|
| `rag/eval/ragflow_internal.py` | 进程内调用 Python `async_chat`，依赖 RAGFlow 运行时；新平台禁止 Python 后端 |
| `rag/eval/ragflow_adapter.py` | 旧版进程内适配路径 |
| `rag/eval/store.py` | 直接 import `api.db.db_models`，绑定 RAGFlow Peewee 环境 |
| `api/apps/services/eval_*_service.py` | 绑定 `DialogService`、`KnowledgebaseService`、`tenant_model`、`settings.STORAGE_IMPL`、Quart 登录态 |
| `api/apps/restful_apis/eval_*.py` | Quart 蓝图与 RAGFlow 鉴权装饰器 |
| `api/db/eval_schema.py` | 依附主库启动的增量 DDL |

### Q2. 哪些代码存在不可忽略的 RAGFlow 强耦合？

| # | 耦合 | 证据 | 新平台处理 |
|---|---|---|---|
| 1 | 进程/路由：评测 API 注册在 Quart `manager`，随主服务 9380 启动 | `eval_run_api.py` L36；`api/apps/__init__.py` L358–365 | 新 FastAPI 服务，独立端口/进程 |
| 2 | ORM：直接使用 `api.db.db_models` 与 `DB.connection_context()` | `eval_run_service.py` L42–74 | 独立 `eval_storage` 模型与连接 |
| 3 | 助手/知识库：直接查 `dialog`、`knowledgebase` | L690–707 | 通过 Target Catalog API |
| 4 | Judge：从 `tenant_model` 读 `base_url/api_key` 并明文放入 plan | L820–828 | 平台级 Judge 配置 + 代理/短时凭据 |
| 5 | Go 凭据：从 `api_token` 表启发式挑选用户 Token | `go_adapter.py` L165–302 | 每 Target 独立服务凭据 |
| 6 | 对象存储：`settings.STORAGE_IMPL`、逻辑桶 `eval-dataset` | `eval_dataset_service.py` L58、L93–101 | 平台自己的 S3/MinIO 客户端 |
| 7 | 检索存储：`settings.docStoreConn` + `rag.nlp.search.index_name()` 校验金标 chunk | `eval_dataset_service.py` L705–742 | 调用 Target 的 `chunks/{id}` API |
| 8 | 认证：`login_required` + `add_tenant_id_to_kwargs` | `eval_*_api.py` | 平台本地用户/JWT/API Key + workspace |
| 9 | 建表：`EvaluationSchema.ensure()` 随主服务启动 | `eval_run_service.py` L457–459 | 独立迁移工具 |
| 10 | 前端：`@/utils/request`、`@/routes`、RAGFlow 登录态、i18n 壳 | eval-center imports | 独立前端壳，复用页面组件 |

### Q3. 独立评测平台应该采用什么技术架构？

**四个可部署单元，逻辑上分层，不拆微服务：**

```
eval-web (React SPA, nginx)
eval-api (FastAPI, Python 3.13)
eval-worker (Python 3.13, 可横向扩 N 份)
infra: MySQL 8 / Redis / S3(MinIO)
```

- **API**：FastAPI + Uvicorn。选它而不是把 Quart 原样搬走，是因为新服务不再需要 RAGFlow 的 Flask 全局对象，且 FastAPI 自带 Pydantic 契约与 OpenAPI，前端和契约测试可直接复用。
- **领域核心**：`eval_core`，从 `rag/eval` 迁移，保持纯 Python、无 I/O。
- **持久化**：MySQL 8 + Peewee 3。保留原有 Peewee 查询语义，避免把 1900 行编排逻辑重写成 SQLAlchemy；迁移工具用版本化 SQL + 校验表，而不是引入重量级 ORM 迁移框架。
- **队列**：Redis Streams，沿用 `schema_version=1`、消费组、ACK、XAUTOCLAIM、DLQ。
- **指标**：DeepEval 4.3.4 固定在 Worker 镜像/虚拟环境；API 只读指标目录，不加载 DeepEval。
- **前端**：React 18 + Vite + TypeScript + Tailwind + 现有 `components/ui`，复用 `/eval-center` 页面；替换请求层、路由、登录态。
- **不引入**：Kafka、Kubernetes、独立配置中心、服务网格。当前数据量（54 Run / 402 Case / 1359 Metric）和团队规模不支持这些组件的维护成本。

### Q4. 当前 Go 后端需要新增哪些 API？

在 `cmcc_ragflow` 中**只做加法**，不改现有 `/api/v1/chat/completions` 的语义：

```
GET  /api/v1/eval-target/version
GET  /api/v1/eval-target/capabilities
GET  /api/v1/eval-target/chats
GET  /api/v1/eval-target/chats/{chat_id}
GET  /api/v1/eval-target/kbs
GET  /api/v1/eval-target/kbs/{kb_id}
GET  /api/v1/eval-target/chunks/{chunk_id}?kb_id=...
POST /api/v1/eval-target/execute
```

配套改造：

1. **服务级鉴权中间件**：`Authorization: Bearer <eval-target-service-token>`，Token 绑定租户；不再使用用户 `api_token`。首版可用部署级环境变量 + SHA-256 校验，避免改库表。
2. **版本元数据**：通过 `-ldflags` 注入 `build_version`、`git_commit`、`build_time`；`/version` 返回结构化信息。
3. **助手配置快照**：复用 `GetChat` 已有字段（`prompt_config`、`llm_setting`、`kb_ids`、`top_k`、`similarity_threshold`、`rerank_id` 等），但必须脱敏，不返回任何 API Key。
4. **执行端点**：复用内部 `ChatSessionService` 管道，强制 `store_history=false`、不建 Session/Conversation/Message；用 `request_id` 做幂等；导出 `knowledge`、`retrieval_rankings`、`token_usage`、`latency_ms`。
5. **审计**：结构化日志记录 `request_id/run_id/case_id/chat_id/status/latency`，默认不记录问题和答案。
6. **契约常量**：`api_contract_version = "1.0"`，能力列表显式声明。

预计新增 1.5k–2k 行 Go（含测试）。现有 Go 评测相关扩展（`include_evidence`）保留不动，作为 Legacy 适配器的兼容基础。

### Q5. 如何设计统一 Target API，保证未来不同 RAG 版本接入？

- **契约版本化**：`api_contract_version` 采用 `MAJOR.MINOR`；新增可选字段升 MINOR，破坏性变更升 MAJOR。
- **能力显式声明**：`/capabilities` 返回布尔能力矩阵与不支持原因；业务代码禁止靠字段存在性猜测。
- **适配器隔离**：`TargetAdapter` 协议 + `AdapterRegistry`；`EvalTargetV1Adapter` 对接新契约，`LegacyGoChatAdapter` 对接当前 `cmcc_ragflow v0.27.2`。业务层只依赖标准 `ExecutionResult`。
- **注册即接入**：新 RAG 版本只要实现契约 v1，平台不改核心代码；不兼容版本新增一个 Adapter 类并注册，不改评测/报告/Worker。
- **禁止散落版本判断**：版本判断只允许出现在 `AdapterRegistry.resolve()` 一处。

### Q6. 数据库、Redis、对象存储如何独立？

| 资源 | 方案 | 独立性 |
|---|---|---|
| MySQL | 独立数据库 `rag_eval`（独立账号、独立迁移、独立备份）；生产建议独立实例 | 不读 `rag_flow` 任何表；迁移期只做一次性只读导出 |
| Redis | 独立实例或独立 DB + 前缀 `eval:`；Stream `eval:queue`、组 `eval:workers`、DLQ `eval:queue:dead` | 不与 RAGFlow 解析队列混用 |
| 对象存储 | 独立 S3/MinIO 配置与 Bucket `rag-eval-datasets`；按 `workspace/dataset/version` 分层 | 不使用 `settings.STORAGE_IMPL` |
| 凭据 | Target Token / Judge Key 用 AES-256-GCM 加密存储；`EVAL_MASTER_KEY` 由环境或 KMS 提供 | 与 RAGFlow 配置完全分离 |

迁移初期允许与 `rag_flow` 同实例但不同 database/schema、不同账号；P5 切换后再物理拆分。这样既满足“评测平台不访问 RAGFlow 业务库”，也避免第一天就引入新的数据库运维负担。

### Q7. 如何保留现有 DeepEval、Worker 和报告功能？

- **DeepEval**：`metric_registry`、`deepeval_adapter`、`judge` 原样迁移；版本锁定 4.3.4；测试用 Mock Judge 保证确定性。
- **Worker**：协议、Streams、两阶段执行、心跳、重试、DLQ 复用；把 `RunApiClient` 指向新 eval-api，把“执行 RAG”从 Worker 改为调用 eval-api 的 `executions`（由 eval-api 持有 Target 凭据并调用 Go）。
- **报告**：`performance.py` 公式不改；聚合查询从旧 `eval_run_service` 的读模型迁移；前端报告页复用；新增跨 Target 对比。
- **语义不变**：16 项指标名称、上下文来源、`not_applicable`/`scoring_failed` 区分、超时未知语义全部保持。

### Q8. 如何实现历史数据迁移？

- **规模已探明**：8 数据集、11 版本、206 样本、15 导入日志、54 Run、123 批次、402 Case、1359 Metric、1 Worker 凭据；单租户。
- **映射**：`tenant_id → workspace_id`（单 workspace，保留原 tenant 字符串到 `legacy_tenant_id`）；`chat_id` 与 `dataset_id` 原样保留；新增 `target_id=legacy-cmcc-ragflow`。
- **历史 Run**：写入 `eval_target_snapshot`，`snapshot_status=partial`；缺失的构建版本、助手配置、索引版本明确标记 `unavailable`，不推测。
- **流程**：备份 → 建新库 → 迁移数据集/对象 → 迁移 Run → 迁移凭据 → 校验（数量/校验和/聚合/抽样）→ 并行只读验证 → 切换 → 旧库只读保留 30 天。
- **回滚**：旧库不删不改；新库切换前快照；回滚只需把网关指回旧系统，数据不丢。
- 详见 `docs/migration-plan.md`。

### Q9. 哪些工作必须修改 cmcc_ragflow，哪些只需要在新评测仓库完成？

| 工作 | 新仓库 | cmcc_ragflow |
|---|---|---|
| 评测 API/服务/Worker/前端 | ✅ 100% | — |
| 独立数据库/迁移/对象存储 | ✅ | — |
| Target 管理/适配器/凭据/快照 | ✅ | — |
| Target API 契约实现（Go） | 契约定义与测试 | ✅ 新增 handler/service/middleware |
| 版本/构建元数据（Go） | 消费方 | ✅ ldflags + `/version` |
| 执行端点幂等/证据导出（Go） | 消费方 | ✅ 复用管道 + 新端点 |
| 旧评测代码下线 | — | ⏸ P5 切换并获批准后 |
| RAG 业务表结构 | — | ❌ 不改 |

原则：**cmcc_ragflow 只增加“被评测能力”，不承接评测状态、报告和数据集。**

### Q10. 最终如何验证评测平台真正实现独立运行？

必须通过以下“断依赖”矩阵，缺一不可：

| 场景 | 预期 |
|---|---|
| 所有 Target 关闭，启动 eval-api/worker/web | 平台正常启动，可登录、看历史、管数据集/目标，Run 创建时报“目标不可用” |
| 停止 RAGFlow Python 9380 | 评测平台无任何功能受影响 |
| 断开 eval 库到 `rag_flow` 的访问 | 平台功能正常（证明无隐式依赖） |
| 两个 Target 使用相同 `chat_id`/`kb_id` | 数据、报告、快照不串 |
| 注册一个契约 v1 的 Mock Target | 不改核心代码即可完成 Run 与报告 |
| 注册 Legacy cmcc Target | 通过 `LegacyGoChatAdapter` 完成 Run，能力缺口显式标注 |
| 修改 Target 配置 | 历史 Run 快照不变 |
| 关闭 Target A | Target B 与平台不受影响 |
| 迁移后历史 Run 打开报告 | 指标、状态、样本与旧系统一致 |
| 删除/重建 eval 库 | 可用迁移脚本从零初始化（历史数据除外） |

---

## 3. 现状基线复核（源码 + 运行态）

以下事实均已在本机验证，作为设计输入。

### 3.1 运行态

| 项 | 实测 |
|---|---|
| Python 主服务 | `9380`，PID 5077，`api/ragflow_server.py` |
| Go API | `9384`，容器 `rg-go-api-9384`，镜像 `cmcc-ragflow:v0.27.2-main-5582125` |
| Go Admin / Ingestor | `9383` / `rg-go-ingestor` |
| 评测 API 归属 | `9380`；`/api/v1/eval/metrics` → 401 |
| Go 评测路由 | 无；同路径 `9384` → 404 |
| Worker | PID 48，cwd `rag_eval_worker`，venv `/opt/ragflow-eval/venv` |
| Worker 环境文件 | systemd `EnvironmentFile=/root/p42/worker.env`（与文档中的 `/etc/ragflow-eval/worker.env` 不一致） |
| 前端开发代理 | `API_PROXY_SCHEME=hybrid`；`.env.development` 默认是 `go`（会导致评测 404） |

### 3.2 数据

| 表 | 行数 |
|---|---:|
| `eval_dataset` | 8 |
| `eval_dataset_version` | 11 |
| `eval_dataset_sample` | 206 |
| `eval_dataset_import_log` | 15 |
| `eval_run` | 54 |
| `eval_run_batch` | 123 |
| `eval_case_result` | 402 |
| `eval_metric_result` | 1359 |
| `eval_worker_credential` | 1 |

Run 状态分布：`go` completed 10 / failed 7 / partial 4 / canceled 9；`python` completed 7 / failed 5 / partial 6 / canceled 6。单租户；`chat_id` 无空值；`judge_model` 空值 1 条。

### 3.3 与报告的差异/补充

- 报告结论全部成立；本阶段补充了：单租户、Worker 环境文件漂移、前端开发代理默认 `go` 会打断评测、各表实际行数。
- `rag/eval/store.py` 属于 RAGFlow 环境专用持久化，不应迁移；迁移的是其数据，不是其代码。
- 当前 Go `GetChat` 已返回 `prompt_config`、`llm_setting`、`kb_ids`、`top_k`、`similarity_threshold`、`rerank_id` 等字段，可作为 Legacy 快照来源；但仍需脱敏与字段映射。

---

## 4. 目标与非目标

### 4.1 目标

1. 评测平台独立部署、独立数据库、独立对象存储、独立账号体系。
2. 通过 HTTP 管理多个 Go RAG Target，按 `target_id + 对象 ID` 隔离。
3. 统一、版本化、可扩展的 Target API；新版本注册即接入，不复制评测逻辑。
4. 保留现有数据集、16 项指标、两阶段执行、Run 状态机、报告与对比。
5. 每次 Run 固化 Target Snapshot，历史 Run 可追溯。
6. 凭据加密、最小暴露、SSRF 防护、审计。
7. 现有数据完整迁移，旧系统只读保留。

### 4.2 非目标

- 不直接连接任何 RAG 的 MySQL/ES/Infinity/Milvus。
- 不依赖任何 RAG 的 Python 运行时。
- 不为每个 RAG 版本复制一套评测逻辑。
- 不改变指标计算语义、阈值或状态含义。
- 不删除旧评测数据/旧代码（除非后续明确批准）。
- 不引入 Kubernetes、Kafka、服务网格等当前规模不需要的组件。

---

## 5. 总体架构

### 5.1 部署视图

```
                        ┌──────────────────────────────┐
   浏览器 ──HTTPS──────▶│ eval-web (nginx + React SPA) │
                        │  /            → 静态资源      │
                        │  /api/v1      → eval-api     │
                        └──────────────┬───────────────┘
                                       │
                        ┌──────────────▼───────────────┐
                        │ eval-api (FastAPI, 9385)     │
                        │  - auth / workspace          │
                        │  - target registry & catalog │
                        │  - dataset / run / report    │
                        │  - RAG execution (credential)│
                        │  - internal worker API       │
                        └───┬───────────┬───────────┬──┘
                            │           │           │
             ┌──────────────▼──┐  ┌─────▼─────┐  ┌──▼──────────────┐
             │ MySQL rag_eval  │  │ Redis     │  │ S3 / MinIO      │
             │ (独立库/账号)    │  │ eval:*    │  │ rag-eval-datasets│
             └─────────────────┘  └─────┬─────┘  └─────────────────┘
                                        │ Streams
                              ┌─────────▼──────────┐
                              │ eval-worker × N     │
                              │ DeepEval + Judge    │
                              │ 只回写指标，无 Target│
                              │ 长期凭据             │
                              └─────────┬──────────┘
                                        │ HTTPS + 服务凭据
                        ┌───────────────▼────────────────┐
                        │ RAG Target A (Go 9384)          │
                        │ RAG Target B (Go 9384)          │
                        │ RAG Target C (Go 9384)          │
                        │ 各自独立 DB/Redis/知识库         │
                        └─────────────────────────────────┘
```

### 5.2 关键边界

1. **eval-api 持有 Target 凭据并执行 RAG**；Worker 不持有长期 RAG 凭据。这保留了现有“RAG 在服务端、指标在 Worker”的两阶段划分，同时满足凭据最小暴露。
2. **eval-api 是唯一访问 MySQL/S3 的服务**；Worker 只通过内部 HTTP 回写。
3. **Target 只暴露评测所需 API**；平台不读 Target 的业务库、不读其 ORM、不读其检索存储。
4. **前端只访问 eval-api**；不再直接调 `/api/v1/chats`、`/api/v1/datasets`。

### 5.3 逻辑模块

| 模块 | 职责 | 是否独立部署 |
|---|---|---|
| `eval_api` | HTTP 入口、鉴权、编排、报告读模型、内部 Worker API | 是 |
| `eval_core` | 契约、指标注册、评估器、DeepEval 适配、性能公式 | 库 |
| `eval_target` | Target CRUD、凭据、探测、Catalog、Adapter、执行 | 库（随 API） |
| `eval_dataset` | 数据集/版本/样本、导入解析、对象存储 | 库（随 API） |
| `eval_run` | Run 状态机、批次、快照、指标持久化、聚合 | 库（随 API） |
| `eval_worker` | Redis 消费、指标打分、重试/DLQ | 是 |
| `eval_judge` | Judge 配置、代理调用、短时凭据 | 库（随 API） |
| `eval_storage` | 数据库连接、模型、迁移、S3 客户端 | 库 |
| `eval_web` | 管理前端 | 是 |

---

## 6. 技术选型与理由

| 关注点 | 选择 | 理由 | 备选与不选原因 |
|---|---|---|---|
| API 框架 | FastAPI + Uvicorn | 异步 HTTP、Pydantic 契约、OpenAPI、测试友好 | Quart：会继承 RAGFlow 的 Flask 风格全局对象；Flask：缺原生异步 |
| 语言版本 | Python 3.13 | Worker/DeepEval 已锁定 3.13；复用现有 wheelhouse | 3.11：DeepEval 依赖与现有锁文件不匹配 |
| ORM | Peewee 3 | 现有查询语义可直接迁移，减少 1900 行重写风险 | SQLAlchemy 2：更主流，但迁移成本高、收益低 |
| 数据库 | MySQL 8.0 | 与现有数据类型/排序/字符集一致，迁移成本最低 | PostgreSQL：JSON 更强，但需要全量类型/查询适配 |
| 迁移工具 | 版本化 SQL + `schema_migration` 表 + 校验和 | DDL 可控、可审计、无框架锁定 | Alembic：面向 SQLAlchemy；peewee-migrate：生态较小 |
| 队列 | Redis Streams | 现有机制成熟（ACK/XAUTOCLAIM/DLQ），团队熟悉 | Kafka：运维成本远超当前量级 |
| 对象存储 | S3 API（MinIO 兼容） | 可离线、可替换、与云厂商兼容 | 本地磁盘：不利于多副本与迁移 |
| 指标 | DeepEval 4.3.4 | 现有语义与规则版本已固定 | 升级需单独评估分数漂移 |
| Judge | OpenAI 兼容 HTTP | 现有 `VLLMJudge` 可直接复用 | 厂商 SDK：增加锁定 |
| 前端 | React + Vite + TS + Tailwind | 复用现有 eval-center 组件与样式 | 重写：浪费且易丢交互细节 |
| 认证 | JWT + Argon2id + API Key（哈希） | 简单、可离线、无外部 IdP 依赖 | OIDC：可选，不作为首版必需 |
| 凭据加密 | AES-256-GCM + key_id | 标准、可轮换、无额外服务 | Vault：首版过重，可后续接入 |
| 部署 | Docker Compose | 与现有运维一致，单机可落地 | K8s：当前规模不需要 |

### 6.1 同步/异步边界

- API 的 HTTP 调用（Target、Judge 代理）使用 `httpx.AsyncClient`。
- 数据库使用 Peewee 同步连接，通过 `anyio.to_thread.run_sync` 隔离，避免阻塞事件循环。
- Worker 维持现有“线程 + 同步 HTTP”模型，减少行为变化。
- 不在 API 进程内运行 DeepEval；指标只在 Worker 中计算。

---

## 7. 项目目录

```
rag-evaluation-platform/
├── README.md
├── pyproject.toml
├── requirements-api.lock
├── requirements-worker.lock
├── .env.example
├── Makefile
├── docker/
│   ├── Dockerfile.api
│   ├── Dockerfile.worker
│   ├── Dockerfile.web
│   ├── docker-compose.yml
│   ├── docker-compose.external.yml
│   └── nginx/eval.conf
├── migrations/
│   ├── 0001_init.sql
│   ├── 0002_target_snapshot.sql
│   ├── 0003_judge_and_audit.sql
│   └── README.md
├── scripts/
│   ├── migrate.py
│   ├── seed.py
│   ├── rotate_master_key.py
│   └── migrate_legacy.py
├── src/
│   ├── eval_core/
│   │   ├── contracts.py
│   │   ├── metric_registry.py
│   │   ├── deepeval_adapter.py
│   │   ├── performance.py
│   │   ├── evaluators/
│   │   │   ├── base.py
│   │   │   ├── domain.py
│   │   │   ├── retrieval.py
│   │   │   └── registry.py
│   │   ├── judge/
│   │   │   ├── base.py
│   │   │   ├── openai_compatible.py
│   │   │   └── mock.py
│   │   └── errors.py
│   ├── eval_storage/
│   │   ├── db.py
│   │   ├── models.py
│   │   ├── repositories/
│   │   │   ├── datasets.py
│   │   │   ├── runs.py
│   │   │   ├── targets.py
│   │   │   └── audit.py
│   │   ├── object_store.py
│   │   └── crypto.py
│   ├── eval_target/
│   │   ├── registry.py
│   │   ├── credentials.py
│   │   ├── catalog.py
│   │   ├── client.py
│   │   ├── ssrf.py
│   │   └── adapters/
│   │       ├── base.py
│   │       ├── registry.py
│   │       ├── v1.py
│   │       └── legacy_go_chat.py
│   ├── eval_dataset/
│   │   ├── parser.py
│   │   ├── service.py
│   │   └── validators.py
│   ├── eval_run/
│   │   ├── service.py
│   │   ├── dispatcher.py
│   │   ├── snapshot.py
│   │   ├── executor.py
│   │   ├── report.py
│   │   └── compare.py
│   ├── eval_judge/
│   │   ├── service.py
│   │   └── proxy.py
│   ├── eval_api/
│   │   ├── main.py
│   │   ├── deps.py
│   │   ├── auth.py
│   │   ├── routers/
│   │   │   ├── auth.py
│   │   │   ├── targets.py
│   │   │   ├── datasets.py
│   │   │   ├── runs.py
│   │   │   ├── metrics.py
│   │   │   ├── judges.py
│   │   │   ├── internal.py
│   │   │   └── system.py
│   │   └── schemas/
│   └── eval_worker/
│       ├── main.py
│       ├── config.py
│       ├── protocol.py
│       ├── streams.py
│       ├── engine.py
│       ├── runner.py
│       └── http_client.py
├── web/
│   ├── package.json
│   ├── vite.config.ts
│   └── src/
│       ├── main.tsx
│       ├── routes.tsx
│       ├── api/
│       ├── auth/
│       ├── components/
│       ├── features/
│       │   ├── overview/
│       │   ├── targets/
│       │   ├── datasets/
│       │   ├── runs/
│       │   ├── reports/
│       │   ├── compare/
│       │   └── settings/
│       ├── locales/
│       └── styles/
├── tests/
│   ├── unit/
│   ├── contract/
│   ├── integration/
│   ├── migration/
│   └── fixtures/
└── docs/
    ├── architecture.md
    ├── api-contract.md
    ├── database-design.md
    ├── migration-plan.md
    └── deployment.md
```

> P1 只创建骨架与最小可运行链路；上表中的 `features/*` 可在 P4 逐步填充。

---

## 8. 模块职责与依赖规则

### 8.1 分层

```
entrypoints (eval_api, eval_worker)
        │
application (eval_run, eval_dataset, eval_target, eval_judge)
        │
domain (eval_core)
        ▲
adapters (eval_storage, object_store, http clients)
```

**硬性规则**

1. `eval_core` 不得 import `eval_storage`、`eval_target`、`fastapi`、`peewee`、`boto3`。
2. `eval_run` 不得 import 任何 RAG 项目的模块；只依赖 `eval_core` 与仓储端口。
3. `eval_worker` 不得连接 MySQL/S3，只能调用 eval-api 内部接口。
4. 版本判断只允许在 `eval_target/adapters/registry.py`。
5. 所有外部 URL 必须经过 `ssrf.py` 校验，禁止业务代码直接 `httpx.get`。
6. 所有凭据只在 `credentials.py` 解密，日志统一脱敏。

### 8.2 端口（Protocol）

```python
class TargetCatalogPort(Protocol):
    async def probe(self, target: TargetConfig) -> TargetDescriptor: ...
    async def list_chats(self, target: TargetConfig) -> list[ChatDescriptor]: ...
    async def get_chat(self, target: TargetConfig, chat_id: str) -> ChatDescriptor: ...
    async def list_kbs(self, target: TargetConfig) -> list[KbDescriptor]: ...
    async def get_kb(self, target: TargetConfig, kb_id: str) -> KbDescriptor: ...
    async def get_chunk(self, target: TargetConfig, chunk_id: str, kb_id: str) -> ChunkDescriptor: ...

class TargetExecutorPort(Protocol):
    async def execute(self, target: TargetConfig, req: ExecuteRequest) -> ExecuteResult: ...

class DatasetObjectStore(Protocol):
    def put(self, key: str, data: bytes) -> None: ...
    def get(self, key: str) -> bytes: ...
    def delete(self, key: str) -> None: ...
```

---

## 9. 核心执行流程

### 9.1 创建 Run

```
1. 校验 workspace / 权限
2. 读取 target；若 disabled → 409 target_disabled
3. 读取 target 能力缓存；过期则 probe；不可达 → 409 target_unreachable
4. 校验 chat 属于 target；读取 ChatDescriptor（prompt/model/retrieval/kb_ids）
5. 校验 dataset/version 属于 workspace；计算 dataset_hash
6. 组装 TargetSnapshot（版本、能力、助手配置、KB 信息、hash）
7. 解析 metric_names；记录每个指标的 rule_version
8. 解析 judge 配置；保存 judge snapshot（不含密钥）
9. 事务写入 eval_run + eval_target_snapshot + eval_case_result（pending）
10. 按 batch_size 写 eval_run_batch，由 eval-api 进程内 BackgroundTasks 执行 RAG；
    Run 收敛为 completed/partial 后，才向 Redis Stream 派发评分批次
```

**关键点**

- Target 不可达时不允许创建“假装排队”的 Run；直接返回明确错误。
- Snapshot 在创建时固化，后续 Target 配置变化不影响历史 Run。
- `dataset_hash` 覆盖版本内全部样本的规范化 JSON，保证对比时数据集一致。

### 9.2 执行 RAG（第一阶段，eval-api）

```
eval-api BackgroundTasks（按 Batch 顺序）:
  - 获取 case 级执行权
  - 幂等检查（已有终态快照则返回）
  - 读取 run.target_snapshot + target 凭据（解密）
  - adapter.execute(ExecuteRequest)
      → HTTPS → Target /api/v1/eval-target/execute
  - 映射为 RAGExecutionResult
  - 立即持久化 eval_case_result（answer/context/knowledge/rankings/latency/token）
Run 收敛为 completed/partial 后，按 Batch XADD rag_eval_queue
```

Worker 不执行 RAG、不接触 Target 凭据，也不重写执行证据。

### 9.3 评分（第二阶段，eval-worker）

```
Worker: XREADGROUP rag_eval_queue
Worker: GET /internal/runs/{id}/plan
  - 读取已持久化 golden + RAG 快照 + 指标名 + judge_model_ref
  - 逐指标执行确定性规则、DeepEval 或 G-Eval
  - G-Eval 经 POST /internal/judge 由 eval-api 解密 Key 并调用上游
  - 单指标失败只标记该指标 scoring_failed，不中断其他指标
Worker: POST /internal/runs/{id}/results（按 case_result_id + metric_name 幂等）
Worker: POST /internal/runs/{id}/batches/{batch_id}
Worker: POST /internal/runs/{id}/complete
  - 结果齐备后写 completed_count/not_applicable_count
    /scoring_failed_count/execution_failed_count 与 extra.scoring_status
```

**失败语义**

| 阶段 | 失败 | 处理 |
|---|---|---|
| Target 连接/认证 | `target_unreachable` / `target_auth_failed` | case `execution_failed`，`failure_kind=error`，不重试 401/403 |
| Target 超时 | `target_timeout` | `failure_kind=timeout`，按批次重试策略 |
| 能力不支持 | `capability_unsupported` | case `execution_failed`，错误码持久化；不伪造数据 |
| Judge/指标失败 | `scoring_failed` | 该指标无分数；不影响 RAG 快照和其他指标 |
| 指标不适用 | `not_applicable` | 记录原因，`score=NULL`，不计 0 分 |

P3.2 已实现 16 项指标注册表、Worker 队列、结果持久化和查询 API。
`evidence_groups` 只接受 Chunk ID 组；evidence-unit ID 形态返回 NA。
检索指标要求 golden `gold_chunk_ids` 与目标语料 ID 同源，否则真实计算为 0，
必须在报告中同时给出数据对齐告警，不能当作 Target 质量结论。

### 9.4 报告与对比（P3.3 实现）

```
POST /runs/{run_id}/report
  1. 读取 Run + 全部 case/metric 结果（workspace 校验）
  2. stats：均值/中位数/P90/通过率、5 桶分布、延迟 P50/P95/P99
  3. 复用 Run 快照、数据集/版本、Target/Judge 信息；生成数据质量告警
  4. content_hash = sha256(report_content)；report_version = max + 1
  5. 写 eval_report（summary + report_content，不复制完整原始 Case）

POST /runs/compare
  1. 校验两个 Run 的 dataset_id + version_id 完全相同
  2. 建立 case_id 配对；计算 Case/指标覆盖、rule_version/Judge 差异
  3. 逐指标 delta 只对两侧 completed 的配对 Case 计算
  4. 写 eval_run_comparison + report_type=comparison 的 eval_report

GET /reports/{id}/export?format=json|html
  - JSON：持久化报告 + 关联 cases
  - HTML：自包含 CSS，逐 Case 使用 <details>，不依赖前端资源
```

**统计口径**

- 指标 `mean`/`median`/`p90`/`pass_rate` 只使用 `status=completed` 的结果；
  `not_applicable`、`scoring_failed`、`execution_failed` 的 `score` 为空，不参与计算，
  也绝不按 0 处理。
- `overall_avg_score` 按 completed 结果数加权，明确标注为跨指标参考值，不是统一
  质量总分。
- 延迟统计只使用成功且 `latency_ms>0` 的 Case；`p50/p95/p99` 由 `stats.py` 计算。
- `data_quality` 显式区分 `gold_chunk_ids`、`actual_chunk_ids`、`evidence_unit_ids`、
  `document_ids` 四套标识；零交集时输出 warning，不能据此判断 Target 检索能力差。

**对比口径**

- 对比前置条件：同一 `dataset_id` + `version_id`；否则创建失败。
- `compatibility` 记录 Case/指标覆盖、规则版本、Judge 模型和 warnings；规则版本不一致
  时不产生可比较 delta，只标记不可比。
- 逐题 `change` 分为 improved/regressed/same/mixed/unmatched；逐指标 delta 只对
  `paired_cases_completed_only` 计算，未配对/NA/失败不补 0。
- 能力不支持、不适用、评分失败、真实 0 分在 API、HTML 和 JSON 中始终保持可区分。

报告与对比分别持久化在 `eval_report` 与 `eval_run_comparison`；报告版本只追加、不覆盖。
当前实现不把完整原始 Case 复制进报告，读取时按 `run_id`/`comparison_id` 关联查询。

---

## 10. Target 抽象与适配器

### 10.1 适配器协议

```python
class TargetAdapter(Protocol):
    contract_version: str
    async def probe(self) -> TargetDescriptor: ...
    async def list_chats(self) -> list[ChatDescriptor]: ...
    async def get_chat(self, chat_id: str) -> ChatDescriptor: ...
    async def list_kbs(self) -> list[KbDescriptor]: ...
    async def get_kb(self, kb_id: str) -> KbDescriptor: ...
    async def get_chunk(self, chunk_id: str, kb_id: str) -> ChunkDescriptor: ...
    async def execute(self, req: ExecuteRequest) -> ExecuteResult: ...
```

### 10.2 解析规则

`AdapterRegistry.resolve(descriptor, pinned=None)`：

1. 若 Target 配置显式 `adapter_name`，使用它（用于特殊部署）。
2. 否则按 `api_contract_version` 的主版本选择：`1.x → EvalTargetV1Adapter`。
3. 若 Target 无 `/eval-target/version`（404）但 `/api/v1/chat/completions` 可用 → `LegacyGoChatAdapter`。
4. 无法识别 → 注册失败，返回 `unsupported_contract`，不猜测。

### 10.3 Legacy 适配器能力矩阵

| 能力 | Legacy（当前 v0.27.2） | 说明 |
|---|---|---|
| execute | ✅ | `POST /api/v1/chat/completions` |
| retrieval_context | ✅ | `reference.chunks[].content` |
| prompt_context | ✅（有 `knowledge` 时） | `include_evidence=true` |
| retrieval_rankings | ✅（有字段时） | `retrieval_rankings` |
| token_usage | ⚠️ 有则用 | 当前实现可能为空 |
| latency | ✅ | 平台侧计时 |
| idempotency | ⚠️ 平台侧 | 目标不识别 `request_id`，平台单飞 + 去重 |
| chat_snapshot | ✅（字段可用时） | `GET /api/v1/chats/{id}`，需脱敏 |
| kb_version | ❌ | 标记 `unavailable` |
| chunk_lookup | ❌ | 金标 chunk 校验标记 `unsupported` |
| 服务级凭据 | ❌ | 过渡期使用专用用户 API Token，绑定单一租户 |

> Legacy 适配器只用于 P2/P5 过渡，不作为长期契约。新部署必须实现 v1。

### 10.4 新版本接入流程

1. RAG 团队按 `docs/api-contract.md` 实现 v1（或升级到 v2）。
2. 在平台注册 Target，填 `base_url + 服务凭据`。
3. 点击“测试连接”：平台调用 `/version`、`/capabilities`，列出助手/知识库。
4. 若主版本已支持，直接创建 Run；若不支持，新增 Adapter 并注册，不改评测核心。

---

## 11. 可复现性：Target Snapshot

每个 Run 固化 `eval_target_snapshot`（不可变）：

```json
{
  "target": {
    "target_id": "tgt_...",
    "target_name": "cmcc-ragflow-v0.27.2",
    "base_url": "https://rag-v1.internal",
    "product_version": "v0.27.2",
    "build_version": "v0.27.2-main-5582125",
    "git_commit": "5582125",
    "api_contract_version": "1.0",
    "capabilities": {"execute": true, "chunk_lookup": true}
  },
  "chat": {
    "chat_id": "chat_001",
    "assistant_name": "客服助手",
    "prompt": "...",
    "prompt_hash": "sha256:...",
    "model": {"provider": "openai-compatible", "model_name": "qwen2.5-72b"},
    "generation": {"temperature": 0.1, "top_p": 0.9, "max_tokens": 2048},
    "retrieval": {
      "kb_ids": ["kb_1"],
      "top_k": 10,
      "similarity_threshold": 0.2,
      "rerank": {"enabled": true, "model": "bge-reranker"},
      "vector_weight": 0.7
    },
    "config_hash": "sha256:..."
  },
  "kbs": [
    {"kb_id": "kb_1", "name": "产品手册", "doc_count": 120,
     "index_version": "unavailable", "config_hash": "sha256:..."}
  ],
  "evaluation": {
    "dataset_id": "...",
    "dataset_version_id": "...",
    "dataset_hash": "sha256:...",
    "metric_names": ["faithfulness", "..."],
    "metric_rule_versions": {"faithfulness": "deepeval-4.3.4"},
    "judge_model": "qwen2.5-72b",
    "judge_params": {"temperature": 0},
    "platform_version": "0.1.0"
  },
  "snapshot_status": "complete",
  "unavailable_fields": []
}
```

规则：

- 目标不提供的字段写 `null` 并加入 `unavailable_fields`，禁止推测。
- `prompt` 可能含业务敏感信息：加密存储或按 workspace 权限脱敏展示；默认只在报告详情可见。
- Snapshot 写入后不可更新；重新探测只影响新 Run。
- 对比时若 `dataset_hash` 或指标规则版本不同，UI 必须警告，不默认可比。

---

## 12. 安全设计

| 面 | 措施 |
|---|---|
| 平台账号 | Argon2id 密码；JWT 短时 access + 可吊销 refresh；API Key 仅存哈希 |
| 权限 | `admin` / `editor` / `viewer`；workspace 级隔离；Target 凭据仅 admin 可写 |
| Target 凭据 | AES-256-GCM；`v1:<key_id>:<nonce>:<ciphertext>`；响应永不回显 |
| Judge Key | 平台加密保存；Worker 只拿 `judge_model_ref`，通过 eval-api 代理调用或拿 5 分钟短时 token |
| Worker | 专用 Token（哈希存储），绑定 workspace；跨 workspace 一律 404 |
| SSRF | 仅允许 `https`（开发可 `http`）；解析 DNS 后拒绝 loopback/私网/链路本地/元数据地址；禁止重定向；可配置域名白名单；出站代理可选 |
| 传输 | 对外 HTTPS；Target 调用校验证书；可选 mTLS |
| 审计 | 登录、Target 配置变更、凭据轮换、Run 创建/取消、Target 调用（不含问答内容） |
| 日志 | 统一脱敏：Authorization、Token、api_key、password；错误信息截断 500 字符 |
| 限流 | 登录、Target 探测、执行接口按 workspace/target 限流 |

---

## 13. 测试方案

### 13.1 测试金字塔

| 层 | 范围 | 工具 |
|---|---|---|
| 单元 | 指标公式、上下文选择、快照 hash、适配器映射、SSRF 判定、加密 | pytest |
| 契约 | Target v1 JSON Schema、错误码、幂等、能力矩阵 | pytest + jsonschema + Prism/Mock |
| 集成 | API + MySQL + Redis + MinIO + Mock Target 的完整 Run | pytest + testcontainers/Compose |
| 迁移 | 旧库夹具 → 新库；数量/校验和/聚合/抽样 | pytest + MySQL fixture |
| 端到端 | 前端创建 Target/Dataset/Run/报告/对比 | Playwright |
| 性能 | 1000 case、2 Target、Worker 扩缩 | Locust/k6（轻量） |

### 13.2 必须存在的回归夹具

1. **指标语义**：16 项指标在固定样本上的结果与旧系统逐字段一致（Domain 指标必须完全相等；DeepEval 用 Mock Judge 固定响应）。
2. **状态语义**：`completed/partial/failed/canceled`、`not_applicable/scoring_failed/execution_failed/0 分` 的计数与展示一致。
3. **性能语义**：`timeout_rate` 在存在“超时未知”样本时必须为 `null`，不能显示 0%。
4. **Go 契约**：请求体字段、响应字段、`**ERROR**` 前缀、无 `knowledge` 的兼容行为。
5. **迁移夹具**：当前 54/402/1359 行数据的脱敏副本。

### 13.3 独立性验收（对应 Q10）

- 停 Target、停 RAGFlow Python、断开跨库权限三种场景下，平台启动与历史报告正常。
- 两个 Target 使用相同 `chat_id`，Run/报告/快照不串。
- 修改 Target 配置后，历史 Run 快照不变。
- 新增 Mock Target 只需注册，不改代码。

### 13.4 CI 门禁

- `ruff` + `mypy`（核心模块）
- `pytest` 单元/契约/迁移
- 前端 `tsc --noEmit` + `vitest`
- OpenAPI diff 检查（破坏性变更必须升主版本）
- 迁移脚本在空库与旧库副本上各跑一次

---

## 14. 分阶段任务与验收

### P1：独立项目骨架（预计 5–8 人日）

**任务**

1. 建仓库与目录；`pyproject.toml`、锁文件、Makefile。
2. FastAPI 启动、配置加载、结构化日志、健康检查。
3. MySQL 连接、迁移 runner、`0001_init.sql`。
4. Redis 连接、Stream 初始化、Worker 骨架。
5. S3/MinIO 客户端与 Bucket 初始化脚本。
6. 本地用户、JWT、API Key、workspace。
7. Docker Compose（api/worker/web/mysql/redis/minio）。
8. 数据集 CRUD 与导入（先不接 Target）。

**验收**

- [ ] 所有 Target 关闭时，`docker compose up` 正常启动。
- [ ] `/healthz` 只检查 DB/Redis/S3，不检查 Target。
- [ ] 空库可一键迁移；重复执行幂等。
- [ ] 可创建/导入/下载数据集，文件落在独立 Bucket。
- [ ] 无任何 `cmcc_ragflow` import。

### P2：Target 管理与 API 适配（预计 8–12 人日）

**任务**

1. Target CRUD、启停、凭据加密、轮换。
2. 连接测试、版本/能力探测、缓存与健康状态。
3. 助手/知识库/Chunk 目录客户端。
4. `TargetAdapter`、`EvalTargetV1Adapter`、`LegacyGoChatAdapter`。
5. 单题执行、错误码、幂等、SSRF。
6. Go 侧 `eval-target` API（与 P2 并行，需 cmcc 团队配合）。
7. 契约测试与 Mock Target。

**验收**

- [ ] 注册当前 cmcc_ragflow，能读出助手/知识库并执行一题。
- [ ] 返回 `answer/reference/knowledge/rankings/latency`，缺能力时显式报错。
- [ ] 关闭 Target 后平台不受影响。
- [ ] 同一 `request_id` 重放不重复执行。

### P3：迁移评测核心（预计 10–15 人日）

**任务**

1. 迁移 `eval_core`（指标/评估器/Judge/性能）。
2. 数据集版本、Run 状态机、批次、两阶段执行。
3. Redis Streams、Worker、心跳、重试、DLQ。
4. 快照持久化、报告聚合、对比。
5. 删除对 `dialog_service`、`knowledgebase_service`、`settings.docStoreConn`、`tenant_model`、`api_token` 的依赖。

**验收**

- [ ] 16 项指标在新旧系统同夹具上结果一致。
- [ ] Judge 失败不丢 RAG 快照。
- [ ] 代码扫描确认无禁止 import。
- [ ] 1000 case 的 Run 可完成，Worker 可扩到 4 进程。

### P4：前端独立化（预计 8–12 人日）

**任务**

1. 独立 Vite 应用、路由、登录、i18n。
2. 复用 eval-center 页面与组件；替换请求层。
3. Target 管理、目标优先的 Run 创建（先 Target，再助手/知识库）。
4. 报告、证据、性能、跨 Target 对比。
5. Playwright 关键路径。

**验收**

- [ ] 不依赖 RAGFlow 前端壳与登录态。
- [ ] 创建 Run 不再硬编码 `backend='go'`。
- [ ] 相同 `chat_id` 的两个 Target 在 UI 中不混淆。
- [ ] 报告状态四分类清晰可见。

### P5：数据迁移与切换（预计 5–8 人日）

**任务**

1. 备份旧库与 Bucket。
2. ETL：数据集/版本/样本/日志/Run/批次/Case/Metric/凭据。
3. 历史 Run 生成 partial snapshot + legacy Target。
4. 校验：数量、校验和、聚合、抽样、报告渲染。
5. 并行只读；网关切换；旧系统只读保留。

**验收**

- [ ] 迁移前后行数一致：8/11/206/15/54/123/402/1359/1。
- [ ] Run 状态矩阵一致。
- [ ] 随机 20 个 Case 的 answer/context/metric 分数一致。
- [ ] 回滚演练成功（网关指回旧系统）。

### P6：多版本兼容验证（预计 5–8 人日）

**任务**

1. 注册第二个独立 Go RAG Target。
2. 同一数据集分别评测两个 Target。
3. 构造相同 `chat_id`/`kb_id` 的隔离测试。
4. 修改/关闭一个 Target，验证不影响另一个。
5. 用契约 v1 Mock Target 验证“新增目标不改核心代码”。
6. 用不兼容 v2 Mock 验证“新增 Adapter 不破坏 v1”。

**验收**

- [ ] 文档第十节 10 条场景全部通过。
- [ ] 跨 Target 对比报告可用。
- [ ] 新 Target 接入无需改评测/报告/Worker 代码。

---

## 15. 风险与开放问题

| # | 风险 | 影响 | 缓解 |
|---|---|---|---|
| 1 | Go 侧新端点排期不确定 | P2 阻塞 | 先用 Legacy 适配器完成端到端，再替换 v1 |
| 2 | Legacy 无 chunk_lookup / kb_version | 金标校验降级 | 显式标记 `unsupported`，不伪造；v1 补齐 |
| 3 | Prompt 含敏感信息 | 快照泄露 | 加密存储、权限控制、默认脱敏展示 |
| 4 | DeepEval 分数漂移 | 历史对比失真 | 锁定 4.3.4；记录 rule_version；升级需回归 |
| 5 | Judge 非确定性 | 对比噪声 | 固定 temperature=0；记录 Judge 参数；重复采样可选 |
| 6 | SSRF | 内网探测 | 严格 URL 校验 + 出站策略；禁止重定向 |
| 7 | MySQL DDL 自动提交 | 迁移中断 | 小步迁移 + 校验 + 可重入脚本 |
| 8 | 多副本 RAG 并发限流 | 目标过载 | Redis 令牌桶按 target 限流 |
| 9 | 旧 Worker Token 复用 | 安全边界 | 迁移后 30 天内轮换 |
| 10 | 历史 Run 快照不完整 | 可复现性 | 明确 `partial`，不补造；新 Run 必须完整 |

**待确认的问题**

1. 新平台是否需要多租户/多 workspace，还是单团队单 workspace？
2. Target 服务凭据由谁签发（RAG 部署方还是平台）？是否需要过期时间？
3. 是否允许平台保存助手完整 Prompt（可能含业务机密）？还是只存 hash？
4. 跨 Target 对比是否要求同一 Judge 模型？不同 Judge 是否允许但标注？
5. 生产数据库是独立实例，还是先同实例不同库？
6. 前端是否需要接入现有统一门户/SSO？
7. 新仓库最终落地路径：WSL `/root/code/rag-evaluation-platform`，还是当前工作区 `rag-evaluation-platform/`（P1 再定，本文档暂存于工作区）。

---

## 16. 变更边界

| 变更 | 仓库 |
|---|---|
| eval-api / worker / web / migrations / deployment | `rag-evaluation-platform` |
| Target 契约实现、版本信息、服务鉴权、执行端点、审计 | `cmcc_ragflow`（Go，新增） |
| 旧评测 API 下线、旧表清理 | `cmcc_ragflow`（P5 后，需批准） |
| RAG 业务表/索引/检索逻辑 | 不改 |

---

## 17. 指标与上下文语义（必须保持）

| 指标 | 组 | 上下文来源 | 依赖 expected_output |
|---|---|---|---|
| faithfulness | deepeval | `knowledge`（进入 Prompt 的知识块） | 否 |
| answer_relevancy | deepeval | `chunks` | 否 |
| contextual_relevancy | deepeval | `chunks` | 否 |
| contextual_precision | deepeval | `chunks` | 是 |
| contextual_recall | deepeval | `chunks` | 是 |
| answer_correctness | deepeval | `none` | 是 |
| answer_completeness | deepeval | `none` | 是 |
| instruction_following | deepeval | `none` | 否 |
| key_facts | domain | `chunks` | 否 |
| evidence_groups | domain | `chunks` | 否 |
| expected_behavior | domain | `chunks` | 否 |
| hit_rate_at_k / recall_at_k / precision_at_k / mrr / ndcg_at_k | retrieval | `retrieval_rankings` + `gold_chunk_ids` | 否 |

状态语义：

- `not_applicable`：指标前提不满足（无上下文、无金标、能力不支持）。
- `scoring_failed`：评估器/Judge 执行失败，可重试。
- `execution_failed`：RAG 执行失败，指标无法计算。
- `score=0`：真实得分为零，必须与上述三者分开统计。
- `timeout_rate`：存在“超时未知”样本时为 `null`，不是 0%。

---

## 18. P0 交付物与下一步

本阶段交付：本文件 + `api-contract.md` + `database-design.md` + `migration-plan.md` + `deployment.md`。

**下一步**：请审核以下决策点；确认后再进入 P1（仅创建独立项目骨架，不改 `cmcc_ragflow`）：

1. 技术栈：FastAPI + Peewee + MySQL 8 + Redis Streams + S3。
2. 凭据模式：每 Target 服务 Token；Worker 不持长期凭据；Judge 代理。
3. 数据迁移：同实例独立库先行，P5 后再物理拆分。
4. Legacy 适配器：先接入当前 cmcc_ragflow，再补 v1 端点。
5. Prompt 快照：加密存储，默认脱敏展示。

未确认前，不创建代码、不改数据库、不重启任何服务。
