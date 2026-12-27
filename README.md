# rag-evaluation-platform

独立、通用、多版本 RAG 评测平台。**P1.1 基础骨架、P1.2 数据库 Schema/迁移框架、P1.3.1 认证基础、P1.3.2-A 用户管理后端、P1.3.3 数据集管理后端、P2 Target 管理/Legacy 适配器、P3.1 EvalRun 执行引擎、P3.2 指标评分引擎、P3.3 报告/统计分析/Baseline-Candidate 对比、P4.1 前端 Workbench 已完成并验证**；P4.2 已完成管理员登录修复、P1–P4.1 生产部署和真实 2 Case 业务联调，浏览器 UI 验收因 `agent-browser` 超时待补测。真实 Go RAG 单题链路已通过适配器验证，P3.1 已通过平台 HTTP API 完成 5 条真实样本的创建、批量执行、证据落库和结果查询，P3.2 已用真实 Qwen Judge 完成 5 Case × 8 指标的 Worker 评分、持久化、聚合与查询验收，P3.3 已完成真实 Baseline/Candidate 双 Run 的报告生成、版本、低分/检索分析、对比与 JSON/HTML 导出验收，P4.2 已用生产环境真实 Go RAG 和真实 Qwen Judge 完成 2 Case 的执行、评分与报告导出。未修改 `cmcc_ragflow`，未连接其数据库/Redis/对象存储，未迁移任何历史评测数据。

> 公开版文档已将管理员邮箱、实际内网地址和业务记录 ID 替换为示例值。部署时请使用本机配置和实际生成的 ID。

## 本机开发工作台

在项目根目录的私有文件 `.env` 中设置 `EVAL_ENV=development`，并将 `openssl rand -hex 32` 生成的独立随机值填入 `EVAL_WORKBENCH_KEY`。运行 `docker compose -f docker/docker-compose.yml --env-file .env up -d --build eval-api eval-worker`，确保已迁移并初始化默认工作区，然后在 `web/` 执行 `npm run dev`。入口为 http://localhost:6889 。

本机工作台直接进入默认工作区，共用编辑者身份。任何能连接这个本机端口的人均可读写和删除评测资源。不要对外转发该端口。密钥只由开发代理和 API 校验，不要放入前端代码或 VITE_ 环境变量。更换密钥后重建 API 容器并重启 Vite。此模式不注册登录及用户管理路由，已有用户和历史记录保留，Worker 仍需独立鉴权。

未设置密钥或非 development 环境时，API 仍使用原有认证。新版界面不提供登录和用户管理页，独立部署静态前端需由受信任网关提供认证。下文的登录和用户管理说明为早期版本记录。

## 文档

| 文档 | 内容 |
|---|---|
| [docs/architecture.md](docs/architecture.md) | 十个 P0 问题回答、总体架构、模块职责、目录、执行流程、测试方案、P1–P6 任务与验收 |
| [docs/api-contract.md](docs/api-contract.md) | 统一 RAG Target API v1、能力发现、执行契约、错误码、版本管理、适配器、平台 API |
| [docs/database-design.md](docs/database-design.md) | 独立库 `rag_eval` 的 ER、DDL、索引、加密、保留与容量 |
| [docs/migration-plan.md](docs/migration-plan.md) | 现有 54 Run / 402 Case / 1359 Metric 的迁移、校验、切换与回滚 |
| [docs/deployment.md](docs/deployment.md) | Docker Compose、环境变量、Nginx、网络、安全、备份与上线验收 |
| [docs/p1.1-acceptance.md](docs/p1.1-acceptance.md) | P1.1 真实运行验收记录：构建、健康检查、故障注入、测试与独立性检查 |
| [docs/p1.2-schema-review.md](docs/p1.2-schema-review.md) | P1.2 Schema 审查：19 张表、JSON 检查矩阵、workspace 隔离、MySQL 8.0.40 实测与 P0 差异 |
| [docs/p1.2-acceptance.md](docs/p1.2-acceptance.md) | P1.2 验收记录：迁移、测试、S3、P1.1 服务保持运行与边界合规 |
| [docs/runtime-migration-preflight.md](docs/runtime-migration-preflight.md) | 运行栈迁移预检：Git 权限修复、Compose/容器/卷/网络一致性与切换风险 |
| [docs/runtime-migration-acceptance.md](docs/runtime-migration-acceptance.md) | 运行栈迁移验收：eval-init 幂等性、镜像构建、容器重建、网络/卷/标签与健康核验 |
| [docs/p1.2-supplemental-acceptance.md](docs/p1.2-supplemental-acceptance.md) | P1.2 补充验收：双进程迁移锁、DDL 异常释放、Warning 根因修复与完整回归 |
| [docs/p1.3.1-auth-design.md](docs/p1.3.1-auth-design.md) | P1.3.1 认证设计：登录、JWT/Refresh 轮换、Argon2id、角色矩阵与 Workspace 隔离 |
| [docs/p1.3.1-acceptance.md](docs/p1.3.1-acceptance.md) | P1.3.1 认证验收：接口、Token 轮换、Argon2id、角色、Workspace 隔离与测试证据 |
| [docs/p1.3.1-deployment-acceptance.md](docs/p1.3.1-deployment-acceptance.md) | P1.3.1-D 部署验收：9333/9334 端口、JWT/Secure Cookie、管理员、真实认证与回归 |
| [docs/p1.3.2-user-management-design.md](docs/p1.3.2-user-management-design.md) | P1.3.2-A 用户管理设计：CRUD、权限、状态、Workspace、管理员保护、审计与测试方案 |
| [docs/p1.3.2-user-management-acceptance.md](docs/p1.3.2-user-management-acceptance.md) | P1.3.2-A 用户管理验收：接口、认证联动、审计、数据库与完整回归 |
| [docs/p1.3.3-dataset-management-acceptance.md](docs/p1.3.3-dataset-management-acceptance.md) | P1.3.3 数据集管理验收：CRUD、软删除、JSONL/JSON/CSV 导入、不可变版本、样本、Hash、权限与真实 MySQL/S3 回归 |
| [docs/p2-target-integration-acceptance.md](docs/p2-target-integration-acceptance.md) | P2 Target 管理、凭据、探测、助手/知识库目录、Legacy 适配器、调试执行与真实 Go 单题验收 |
| [docs/p3.1-run-execution-acceptance.md](docs/p3.1-run-execution-acceptance.md) | P3.1 EvalRun 创建、配置快照、Batch/Case、真实 RAG 执行、证据落库、状态收敛与 5 样本验收 |
| [docs/p3.2-metric-scoring-acceptance.md](docs/p3.2-metric-scoring-acceptance.md) | P3.2 16 项指标、DeepEval/G-Eval、Judge 代理、Worker 队列、结果持久化、聚合查询与真实 5 Case 验收 |
| [docs/p3.3-report-comparison-acceptance.md](docs/p3.3-report-comparison-acceptance.md) | P3.3 报告版本、指标统计/分布、低分与检索分析、Baseline/Candidate 兼容性、逐题 delta、JSON/HTML 导出与真实双 Run 验收 |
| [docs/p4.1-workbench-acceptance.md](docs/p4.1-workbench-acceptance.md) | P4.1 前端 Workbench：登录、导航、Dashboard、数据集/Target/Run/报告/对比/用户页面、指标与 Judge 只读接口、导出与浏览器验收 |
| [docs/p4.2-deployment-acceptance.md](docs/p4.2-deployment-acceptance.md) | P4.2 管理员登录修复、密码最小长度 8、生产部署、真实 2 Case 业务联调、Worker 评分、报告导出与浏览器阻塞记录 |
| [migrations/README.md](migrations/README.md) | 迁移文件约定、checksum、锁、dry-run/verify、中断恢复与测试库 |

## P0 核心结论

1. 评测控制面目前寄生在 `cmcc_ragflow` 的 Python 服务中，Go 侧没有评测路由。
2. 解耦后，`eval-api` 持有 Target 凭据并执行 RAG，`eval-worker` 只做指标评分。
3. 新平台通过版本化 `/api/v1/eval-target` 契约接入多个 Go RAG 服务；当前版本用 `LegacyGoChatAdapter` 过渡。
4. 每个 Run 固化 Target Snapshot；历史导入明确标记 `partial`，不伪造配置。
5. 现有 DeepEval、16 项指标、两阶段执行、报告与对比全部保留。

## P1.1 快速启动

```bash
cp .env.example .env
# 必须把 .env 中所有 replace-with-* 替换为本地强随机值；.env 已被 gitignore
docker compose -f docker/docker-compose.yml --env-file .env up -d --build
curl -sS http://127.0.0.1:9333/healthz
```

常用命令：

```bash
make up       # 构建并启动 rag-eval-p1
make health   # 真实请求 /healthz
make migrate  # 应用 pending MySQL 迁移（一次性容器，不重启 API）
make seed     # 创建 default Workspace（幂等，不创建用户）
make test-db  # 创建独立 rag_eval_test 并授权
make test     # 在 Compose 网络内跑单元 + 真实基础设施测试
make ps
make down     # 停止本栈，保留自己的数据卷
```

首次空库迁移：

```bash
make migrate
make migrate  # 重复执行应输出 database is up to date
make seed
```

端口：

| 服务 | 地址 |
|---|---|
| API | `127.0.0.1:9333` |
| Web / Nginx | `127.0.0.1:9334` |
| MySQL | `127.0.0.1:3307` |
| Redis | `127.0.0.1:6380` |
| S3 / MinIO 兼容 API | `127.0.0.1:9002` |
| S3 / MinIO 兼容 Console | `127.0.0.1:9003` |

> 当前对象存储使用本机可用的 `pgsty/silo`（S3 协议兼容实现），因为 Docker Hub/Quay 的官方 MinIO 镜像在此环境被拒绝访问。**它不是官方 MinIO**；P1.2 的契约测试只验证 S3 put/get/list/delete 与 SHA-256。服务、网络、卷完全独立。

## P1.3.3 数据集后端

数据集 API 基础路径为 `/api/v1/datasets`，支持创建、列表、详情、修改、软删除、JSONL/JSON/CSV 导入、版本、样本和内容 Hash。导入文件存入现有 S3 bucket 的 `datasets/` 前缀；测试使用独立的 `p1.3.3-tests/` 前缀。

```bash
# 认证后获取数据集列表
curl -sS http://127.0.0.1:9333/api/v1/datasets \
  -H "Authorization: Bearer <access_token>"

# 上传 JSONL/JSON/CSV，生成新的不可变版本
curl -sS -X POST http://127.0.0.1:9333/api/v1/datasets/<dataset_id>/versions \
  -H "Authorization: Bearer <access_token>" \
  -F "file=@cases.jsonl" \
  -F "comment=first import"
```

版本创建后不提供覆盖或删除接口；删除数据集采用软删除，历史和 S3 对象保留。本阶段代码已提交，但当前运行中的 API 尚未部署该端点，实际部署需单独执行镜像构建与容器更新。

## P2 Target 管理与 Legacy 适配

Target API 基础路径为 `/api/v1/targets`，支持 CRUD、凭据轮换、`/test`、`/probe`、助手/知识库目录和受保护的 `/execute` 调试执行。当前实现只包含 `LegacyGoChatAdapter`，对接现有 `cmcc_ragflow`：

- `GET /api/v1/chats`、`GET /api/v1/chats/{id}`
- `GET /api/v1/datasets`、`GET /api/v1/datasets/{id}`
- `POST /api/v1/chat/completions`，固定 `stream=false`、`store_history=false`、`pass_all_history_messages=true`、`include_evidence=true`

凭据使用 AES-256-GCM 加密，API 只返回指纹。保存凭据前必须在 `.env` 配置 32 字节 base64 的 `EVAL_MASTER_KEY`：

```bash
openssl rand -base64 32   # 写入 EVAL_MASTER_KEY，不要提交
```

真实调用记录显示：`http://127.0.0.1:9384` 可探测为 Legacy，助手目录返回 5 项；LLM `192.0.2.10:8000` 和 bge-m3 Embedding 恢复后，同一数据集样本返回 881 字答案、30 个 `reference_chunks`、19,242 字 `knowledge`、201 个排序候选条目，平台计时 8,139 ms。Legacy 不返回 Token 用量，平台保留 `null`。详见 [docs/p2-target-integration-acceptance.md](docs/p2-target-integration-acceptance.md)。

## P3.1 EvalRun 执行引擎

Run API 基础路径为 `/api/v1/runs`，支持创建 Run（Target + 助手 + 数据集版本 + 指标/批次参数）、配置快照、Batch/Case 生成、后台真实执行、进度、Batch/Case/证据查询和取消。本阶段复用既有 19 张表，不新增 DDL；未做 DeepEval 指标评分。

创建 Run 时固化 `eval_target_snapshot`，包括 Target 版本/契约/能力、助手、模型、生成/检索参数、知识库、数据集 Hash、指标规则版本和 Judge 快照。Legacy 不提供的 `kbs.index_version`、Token 用量等字段显式标记为不可用或 `null`，不伪造。

执行器为 API 进程内 `BackgroundTasks`，按 Batch 顺序调用 P2 的 `LegacyGoChatAdapter`；单题成功保存答案、检索上下文、知识文本、Chunk、排序证据、HTTP 状态和耗时，失败保存 `failure_kind` 与错误信息。Run 收敛为 `completed`、`partial`、`failed` 或 `canceled`。

P3.1 已在独立测试实例（`127.0.0.1:19333`、`rag_eval_test`、独立 S3 前缀和主密钥）通过真实 Go RAG 5 样本验收：状态 completed、成功 5/5、总耗时 42,276 ms，单题 14～30 个 Chunk、14～210 条排序证据；完整回归 **98 passed, 33 warnings**。生产 9333/9334、生产 `.env` 和 `rag_eval` 未变更，生产 API 未重启或重新部署。详见 [docs/p3.1-run-execution-acceptance.md](docs/p3.1-run-execution-acceptance.md)。

## P3.2 指标评分引擎

评分查询 API 位于 `/api/v1/runs/{run_id}/scoring`、`/metrics/summary`、`/metrics`、
`/cases/{case_id}/metrics` 和 `/metrics/{metric_name}/cases`。16 项指标分为
DeepEval 5 项、G-Eval 3 项、domain 3 项和 retrieval 5 项；状态严格区分
`completed`、`not_applicable`、`scoring_failed`、`execution_failed`，后三者的
`score` 为 `NULL`，不会被当成 0 分。

Worker 从 Redis Streams 消费 Batch，只读取已持久化的 RAG 结果，不重新调用 Target，
不覆盖执行证据；Judge Key 只在 `eval-api` 内解密，Worker 仅持有内部 Worker Token。
结果写入 `eval_metric_result`，按 `(case_result_id, metric_name)` 幂等，Run 聚合结果
写回 `completed_count`、`not_applicable_count`、`scoring_failed_count`、
`execution_failed_count` 和 `extra.scoring_status`，未新增 DDL。

P3.2 真实验收 Run `911276256a4653e0a45e10e9cb660cbd`：真实 Go RAG 5/5 Case
成功，真实 Qwen Judge 评分，8 指标产生 40 条结果（35 completed、5 not_applicable、
0 scoring_failed、0 execution_failed）；`faithfulness` 均分 0.989、
`answer_correctness` 均分 0.74。检索指标为 0 是验收数据集 `gold_chunk_ids` 与目标
语料 Chunk ID 未对齐所致，`evidence_groups` 为 NA 是标签使用 evidence-unit ID；
两者均按真实契约返回，未伪造分数，详见
[docs/p3.2-metric-scoring-acceptance.md](docs/p3.2-metric-scoring-acceptance.md)。
完整回归 **115 passed, 33 warnings**。

> P3.2 的 Judge 模型通过既有 `eval_judge_model` 配置；本阶段不新增 Judge 管理 API。
> 生产 9333/9334、生产 `.env`、`rag_eval` 和生产容器未修改。

## P3.3 报告、统计与 Baseline/Candidate 对比

报告 API 基础路径为 `/api/v1`，新增 `eval_report` 与 `eval_run_comparison` 两张表，
报告正文按版本持久化，重新生成不会覆盖历史版本。报告聚合
`eval_case_result`、`eval_metric_result`、Run 和 Target Snapshot，给出指标均值/中位数/
P90/通过率/四类状态计数、5 桶分布、执行耗时、数据质量告警和逐题索引；不复制完整
原始 Case，详细答案和证据在读取时关联查询。

对比要求 Baseline 与 Candidate 使用同一 `dataset_id` 和 `version_id`；逐指标 delta 只对
两侧都 `completed` 的配对 Case 计算，NA/失败不会当成 0。规则版本、Judge、指标集合和
Case 覆盖差异写入 `compatibility` 与告警；不一致时不给可比较 delta 或明确标记。

真实验收使用同一数据集版本的两次真实 Go RAG Run：Baseline
`c74bcce231875e9d9165d6d0f32db376`（5/5 Case，33 completed、5 NA、2 scoring_failed）与
Candidate `24f23be66b655bc5ace889679e6f2d15`（5/5 Case，34 completed、5 NA、1
scoring_failed）。报告版本 1～4 均可查询，Baseline 最新报告
`bdf58836fa2a517eb0d9d9545bea8d3b`；对比
`33eee4f9fc8a561aa8e628b526232fc5` 的 5 个 Case 全部配对，结论为 2 题提升、3 题下降，
`evidence_groups` 因全部 NA 不参与可比较 delta。报告/对比的 JSON 与自包含 HTML 均
已实际导出。完整回归 **123 passed, 33 warnings**。详见
[docs/p3.3-report-comparison-acceptance.md](docs/p3.3-report-comparison-acceptance.md)。

> P3.2 验收 Run `911276256a4653e0a45e10e9cb660cbd` 在 P3.3 全量回归的测试库清理中被
> 删除，无法原样复用；P3.3 用同一套 goldens、Target、Judge 重新执行 Baseline 和
> Candidate，未伪造历史行。生产 `rag_eval` 与 9333/9334/9384 未修改。

## P4.1 前端 Workbench

P4.1 已完成独立前端 Workbench，覆盖登录、Dashboard、数据集、Target、Run、创建向导、Run 详情、Case 证据、报告、对比和用户页面；后端新增只读 `/api/v1/metrics`、`/api/v1/judges`、`/api/v1/comparisons` 契约，供页面读取指标/Judge 配置和历史对比。修复了 CSRF Cookie 路径、`min-w-0` 横向溢出、`execution.avg_ms` 聚合和详情抽屉 Escape 关闭。P4.1 的浏览器流程已在独立验收环境通过，详见 [docs/p4.1-workbench-acceptance.md](docs/p4.1-workbench-acceptance.md)。

## P4.2 管理员登录修复与生产业务联调

P4.2 将密码最小长度统一为 8 字符（`hash_password`、`AuthService`、`UserService`、`create_admin.py`），完成生产 API/Worker/Web 重建与 21 个迁移校验；使用既有 `UserService.reset_password` 恢复管理员登录，未新增公开重置接口，密码未进入源码、Git、文档或日志。

生产环境使用真实 Go RAG Target `http://192.0.2.20:9384`、助手 `go-chat`、2 Case 数据集和真实 Qwen Judge 完成联调：Run `b6dbe21f29a55c2cbd47ce30c3a4facd` 为 `completed`，2/2 Case 成功，Worker 评分 2/2 完成，`answer_correctness` 平均分 0.95、通过 2/2；报告版本 2 `45fbb1517c535d5b9d5d8e78a05ebcb7` 的 JSON（645,621 bytes）和 HTML（599,600 bytes）均已实际导出。HTTP 层 Web/JS/API 健康检查通过。

> 浏览器 UI 验收尚未完成：真实 `agent-browser` 的 `open`、`get_url`、`tab_list` 均超时，未获得页面快照或截图。HTTP 200 不作为浏览器验收替代证据；待浏览器服务恢复后按验收文档第 7 节补测。
>
> 验收文档：[docs/p4.2-deployment-acceptance.md](docs/p4.2-deployment-acceptance.md)。生产 MySQL/Redis/Silo、Docker 网络、3 个数据卷及 `cmcc_ragflow` 未变更。

## 状态

- [x] P0 设计文档
- [x] P1.1 独立项目骨架、Compose、健康检查、Worker、Web、自动化测试
- [x] P1.2 19 张表 DDL、版本化迁移执行器、默认 Workspace、S3 契约测试、Schema 验收
- [x] P1.3.1 认证基础、JWT/Refresh 轮换、Argon2id、角色权限、Workspace 隔离与部署验收
- [x] P1.3.2-A 用户管理后端、角色/状态联动、管理员保护、审计与真实 MySQL 回归
- [x] P1.3.3 数据集 CRUD、软删除、JSONL/JSON/CSV 导入、不可变版本、样本、内容 Hash、权限与真实 MySQL/S3 回归
- [x] P2 Target CRUD、凭据加密、Workspace 权限、探测、助手/知识库目录、Legacy 适配器与调试执行
- [x] P2 真实 Go RAG 单题答案、检索 Chunk、Prompt 上下文、排序证据与耗时
- [x] P3.1 EvalRun 创建、配置快照、Batch/Case、真实 RAG 执行、证据与结果查询
- [x] P3.2 16 项指标、DeepEval/G-Eval、Judge 代理、Worker 队列、结果持久化、聚合查询与真实 5 Case 验收
- [x] P3.3 报告版本、统计/分布、低分与检索分析、Baseline/Candidate 对比、逐题 delta、JSON/HTML 导出与真实双 Run 验收
- [x] P4.1 前端 Workbench：登录、导航、Dashboard、各业务页面、只读指标/Judge/对比接口与浏览器验收
- [x] P4.2 管理员登录修复、密码最小长度 8、生产部署、真实 2 Case 执行/评分/报告导出
- [ ] P4.2 浏览器 UI 验收补测（`agent-browser` 超时）
- [ ] P3 评测核心整体迁移
- [ ] P5 数据迁移与切换
- [ ] P6 多版本兼容验证

未经确认，不修改 `cmcc_ragflow`、不迁移历史数据、不重启现有业务容器。
