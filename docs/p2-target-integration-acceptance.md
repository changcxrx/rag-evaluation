# P2 Target 管理与真实 Go RAG 单题执行验收

日期：2026-12-07

基线：`3429705`（P1.3.3 验收文档）、`7d7a430`（数据集管理）
范围：Target CRUD、凭据加密、Workspace 权限、连接探测、助手/知识库目录、`LegacyGoChatAdapter`、受保护的调试执行接口，以及一次真实 `cmcc_ragflow` Go API 单题调用。

## 1. 结论

**代码与自动化验收完成；真实单题 RAG 执行已完成。**

- Target 管理、AES-256-GCM 凭据、权限隔离、探测、目录和调试执行已实现，14 项新增测试通过。
- 真实 Go 服务 `http://127.0.0.1:9384` 可访问：`/health` 为 200，`/api/v1/system/version` 为 200，`/api/v1/eval-target/version` 为 404，确认走 Legacy 适配器。
- 真实 `/api/v1/chats` 返回 5 个助手，真实 `/api/v1/datasets` 可读取。
- 首次真实调用时 LLM `http://192.0.2.10:8000/v1/chat/completions` TCP 超时；2026-12-07 重试时 LLM 已恢复，`/api/v1/chat/completions` 返回真实答案。
- 随后 bge-m3 Embedding 也恢复：真实单题返回 **881 字答案、30 个 `reference_chunks`、19,242 字 `knowledge`、201 个排序候选条目**，平台计时 8,139 ms。
- `token_usage` 仍为 `null`，因为 Legacy 非流式响应不提供 usage；没有伪造 Token 数。
- 生产 `rag_eval` 中目前没有数据集/版本/样本；本次样本取自现有金标文件 `/root/code/ragflow/eval_runs/data/goldens_21_clean_dev.jsonl` 第 1 条。

## 2. 实际 Go 源码核对

只读检查 `/root/code/cmcc_ragflow`，未修改源码、数据库、容器或配置。

| 项目 | 实际实现 |
|---|---|
| 实际服务 | `rg-go-api-9384`，host 网络，`--api --port 9384`；`rg-go-admin-9383` 为管理端 |
| 认证 | `/api/v1/chats`、`/api/v1/chat/completions` 使用 `AuthMiddleware`，接受 JWT 或 `api_token` 表 Token |
| 版本 | `GET /api/v1/system/version` 返回 `{"code":0,"data":"3f2dfa7"}`，无结构化产品版本 |
| 助手列表 | `GET /api/v1/chats`，返回 `data.chats[]`、`data.total` |
| 助手详情 | `GET /api/v1/chats/:chat_id` |
| 知识库列表 | `GET /api/v1/datasets`，当前返回 `data[]` |
| 知识库详情 | `GET /api/v1/datasets/:dataset_id` |
| 单题执行 | `POST /api/v1/chat/completions`，`ChatSessionHandler.ChatCompletions` |
| 证据开关 | `include_evidence=true` 时非流式响应增加 `knowledge`、`retrieval_rankings` |
| 不落历史 | `store_history_messages=false` 且 `pass_all_history_messages=true`；`createSessionForCompletion(..., saveSession=false)` 返回内存 Session，不写库 |
| 响应证据 | `data.reference.chunks[]`、`data.knowledge`、`data.retrieval_rankings`、`data.answer` |
| Token 用量 | 当前非流式响应不返回 usage |
| 新契约 | `/api/v1/eval-target/*` 为 404，当前只能使用 Legacy |

`retrieval_rankings` 实际结构为 `{initial: RetrievalStage, final: RetrievalStage}`，不是契约示例的 `{k, items}`。适配器保留原始 `initial`/`final`，并从 `final.items` 计算 `k` 和 `items`；分数只在 Go 返回时保留，不合成。

## 3. 实现

新增 `src/eval_target/`：

| 文件 | 职责 |
|---|---|
| `crypto.py` | AES-256-GCM；格式 `v1:<key_id>:<base64(nonce‖ciphertext‖tag)>`；只存指纹 |
| `client.py` | 标准库 HTTP 客户端；连接/读取超时、TLS 校验开关、401/403/404 与超时映射 |
| `adapters.py` | `TargetAdapter` 协议、`LegacyGoChatAdapter`、`AdapterRegistry`、响应归一化 |
| `models.py` | Target、Probe、ExecuteRequest/ExecuteResult |
| `service.py` | Workspace 隔离 CRUD、凭据轮换、探测缓存、目录、调试执行、审计 |
| `schemas.py` | Pydantic 请求/响应契约；Token 使用 `SecretStr` |
| `router.py` | `/api/v1/targets` 路由与权限 |

### 3.1 API

| 方法 | 路径 | 权限 |
|---|---|---|
| GET/POST | `/api/v1/targets` | VIEW / CREATE |
| GET/PATCH/PUT/DELETE | `/api/v1/targets/{target_id}` | VIEW / UPDATE / UPDATE / DELETE |
| POST | `/api/v1/targets/{target_id}/test` | VIEW，不落探测缓存 |
| POST | `/api/v1/targets/{target_id}/probe` | UPDATE，落版本/能力缓存 |
| GET | `/api/v1/targets/{target_id}/chats` | VIEW |
| GET | `/api/v1/targets/{target_id}/chats/{chat_id}` | VIEW |
| GET | `/api/v1/targets/{target_id}/kbs` | VIEW |
| GET | `/api/v1/targets/{target_id}/kbs/{kb_id}` | VIEW |
| GET | `/api/v1/targets/{target_id}/chunks/{chunk_id}` | VIEW，Legacy 返回 422 `capability_unsupported` |
| POST | `/api/v1/targets/{target_id}/credentials:rotate` | UPDATE |
| POST | `/api/v1/targets/{target_id}/execute` | CREATE，调试单题执行 |

所有查询强制使用 `identity.workspace_id`；客户端不能提交 `workspace_id`。跨 Workspace 的 Target 返回 404。删除 Target 只删除平台配置和凭据，不触碰目标 RAG 服务。

### 3.2 凭据

- 主密钥：`EVAL_MASTER_KEY`，32 字节 base64；未配置时凭据接口返回 503 `target_master_key_missing`。
- 创建/轮换时加密，数据库仅保存 `ciphertext`、`key_id`、`fingerprint`。
- API 只返回 `credential_fingerprint`，从不返回明文、密文或 `key_id`。
- 审计只记录指纹，不记录 Token。
- `key_id` 不匹配或 GCM 认证失败时拒绝解密。

### 3.3 Legacy 执行映射

请求固定为：

```json
{
  "chat_id": "<chat_id>",
  "session_id": "",
  "question": "<sample.input>",
  "stream": false,
  "store_history": false,
  "pass_all_history_messages": true,
  "include_evidence": true
}
```

响应映射：

| 平台字段 | Legacy 来源 |
|---|---|
| `answer` | `data.answer`；空字符串 → `target_empty_answer`；`**ERROR**` 前缀 → `target_upstream_error` |
| `reference_chunks[]` | `data.reference.chunks[]`，保留 chunk/document/content/positions/similarity |
| `knowledge` | 仅当 `data.knowledge` 为非空字符串，否则 `null` |
| `retrieval_rankings` | `data.retrieval_rankings`，保留 `initial`/`final`，并给出 `k`/`items` |
| `token_usage` | 仅当响应存在 usage，否则 `null` |
| `latency_ms` | 平台侧计时 |
| `context_scope` | 有非空 `knowledge` → `prompt`；有 Chunk 无 knowledge → `retrieved`；都没有 → `none` |
| `target_version` | 探测到的版本；Legacy 为 `api_contract_version=legacy` |
| `trace_id` | 仅当目标返回 |

错误码：`target_auth_failed`、`target_timeout`、`target_http_<status>`、`target_upstream_error`、`target_empty_answer`、`capability_unsupported`、`target_unreachable`。

### 3.4 审计

`eval_audit_log` 记录 `target.create/update/delete/probe/credential.rotate/execute`。执行审计只含 `request_id`、`chat_id`、耗时、状态和截断错误码，不含问题或答案。

## 4. 自动化验收

新增测试：

- 单元：凭据加密/解密/篡改/密钥缺失、Legacy 请求体、答案/证据/排序映射、无 knowledge、空 knowledge、空答案、`**ERROR**`、401、探测、未知 Adapter。
- 集成（真实 MySQL）：CRUD、凭据密文与指纹、Workspace 隔离、Viewer 禁止创建、凭据轮换、删除、探测落库、助手/知识库目录、Chunk 422、调试执行与审计脱敏、探测认证失败落库。

结果：

```text
94 passed, 33 warnings in 24.97s
```

新增 14 项测试；警告数保持 33，未引入新警告类别。测试库 `rag_eval_test` 与 S3 测试前缀在用例结束后清理。

真实调用暴露了一个映射问题：Go 在检索失败时仍返回 `knowledge: ""`，原实现会误判 `context_scope=prompt`。已改为仅在 `knowledge` 非空时标记 `prompt`，并补充空 knowledge 用例。

## 5. 真实调用记录

### 5.1 探测与目录

```text
PROBE legacy_go_chat ok 3f2dfa7
caps: execute=true retrieval_context=true prompt_context=true
      retrieval_rankings=true token_usage=false latency=true
      idempotency=false chat_snapshot=true kb_version=false chunk_lookup=false

CHATS 5
CHAT b7ac452d5d4958b282325bdc30038b0c 金标数据集测试-Go [b9d549e456e85f7bb417da5e64719187]
CHAT 450fc85d0ab65871a166d2ab3729c5e5 go-chat [b9d549e456e85f7bb417da5e64719187]
...
```

### 5.2 数据集样本

来源：`/root/code/ragflow/eval_runs/data/goldens_21_clean_dev.jsonl` 第 1 条。

```text
input: 哪些告警的排查需要检查天线？
expected_output: 存在
context: 4 段
```

### 5.3 真实执行

#### 5.3.1 首次调用：LLM 超时

对助手 `b7ac45...`（金标数据集测试-Go）和 `450fc85...`（go-chat）分别执行，均在平台侧得到：

```text
TargetUpstreamError: **ERROR**: failed to send request:
Post "http://192.0.2.10:8000/v1/chat/completions": dial tcp 192.0.2.10:8000: i/o timeout
```

平台映射为 `target_upstream_error`，未返回伪答案。

#### 5.3.2 2026-12-07 重试：LLM 恢复，检索仍失败

用户恢复 LLM 后，对 `450fc85...` 重跑同一数据集样本：

```text
DATASET_SAMPLE 哪些告警的排查需要检查天线？
ANSWER 当前检索结果缺少足够依据，无法确定哪些告警的排查需要检查天线。
       知识库中没有返回相关的告警排查内容，无法为您提供准确的回答。
ANSWER_LEN 117
CHUNKS 0
KNOWLEDGE_PRESENT False
RANKINGS None
TOKEN_USAGE None
LATENCY_MS 1247
CONTEXT_SCOPE none
CAPABILITIES_USED ['latency']
TARGET_VERSION {'api_contract_version': 'legacy'}
```

这次返回的是真实 LLM 答案，但答案本身明确说明没有检索依据；平台把 `knowledge: ""` 归一化为 `null`、`context_scope` 为 `none`，没有把空上下文算作有效证据。

#### 5.3.3 2026-12-07 再次重试：完整链路成功

用户恢复 Embedding 后，对 `450fc85...`（go-chat）重跑同一数据集样本：

```text
DATASET_SAMPLE 哪些告警的排查需要检查天线？
EXPECTED_PRESENT True CONTEXT_DOCS 4
EXECUTE eval_p2_example_001
ANSWER_LEN 881
CHUNKS 30
KNOWLEDGE_PRESENT True KNOWLEDGE_LEN 19242
RANKINGS 201
TOKEN_USAGE None
LATENCY_MS 8139
CONTEXT_SCOPE prompt
CAPABILITIES_USED ['retrieval_context', 'prompt_context', 'retrieval_rankings', 'latency']
TARGET_VERSION {'api_contract_version': 'legacy'}
```

答案开头：

```text
根据知识库内容，以下告警的排查步骤中需要检查天线：

| 序号 | 告警名称 | 天线检查要点 | 来源 |
|------|----------|-------------|------|
| 1 | **GNSS天馈链路故障** | 检查天线安装位置、角度是否符合要求，外观有无破损变形 [ID:12] | [ID:12] |
...
```

前 3 个 `reference_chunks`：

| chunk_id | 文档 | 内容长度 |
|---|---|---|
| `1a5ed7b6875d568b` | `手册/中兴设备常见告警故障处理指导.docx` | 553 |
| `d67f553c34a15e33` | `手册/华为基站常见故障处理指导手册V1.0.docx` | 488 |
| `156405cfaa735f40` | `手册/四川公司干扰排查整治指导手册.docx` | 479 |

`context_scope=prompt` 表示同时取得了 Prompt 级 `knowledge` 和检索 Chunk；`capabilities_used` 明确包含 `retrieval_context`、`prompt_context`、`retrieval_rankings` 和 `latency`，均由真实响应触发。

### 5.4 检索接口

Embedding 恢复后，直接调用真实 `POST /api/v1/retrieval`：

```text
CODE 0 MESSAGE None
KEYS ['chunks', 'doc_aggs', 'labels', 'total']
CHUNKS 5
CHUNK 1a5ed7b6875d568b ...
CHUNK d67f553c34a15e33 ...
CHUNK 156405cfaa735f40 ...
```

该接口只返回 `chunks`、`doc_aggs`、`labels`、`total`，不返回 `retrieval_rankings`；排序证据来自 `/api/v1/chat/completions` 的 `data.retrieval_rankings`。

此前 bge-m3 Embedding 的 Tailscale 地址曾持续返回 502，现已恢复；本次没有再修改 `cmcc_ragflow` 配置或容器。

## 6. 完成情况与剩余项

| 项 | 状态 | 说明 |
|---|---|---|
| 真实答案 | 已完成 | 881 字，真实 LLM 返回 |
| 真实检索 Chunk | 已完成 | 30 个 `reference_chunks` |
| 真实 Prompt 上下文 | 已完成 | `knowledge` 19,242 字，`context_scope=prompt` |
| 真实排序证据 | 已完成 | `retrieval_rankings` 最终阶段 201 个候选条目 |
| 真实 Token 用量 | 不可用 | Legacy 响应不提供，保留 `null` |
| 运行中平台部署 Target 端点 | 未部署 | 本阶段禁止重启长驻 API；且 `.env` 未配置 `EVAL_MASTER_KEY` |
| `/eval-target` v1 | 未实现 | 当前 Go 服务无该路由；本阶段只要求 Legacy |
| Chunk 校验 | 不支持 | Legacy 能力为 false，接口显式 422 |
| 幂等执行 | 未实现 | Legacy 不支持 request_id；调试接口不做跨实例去重 |

未通过修改 `cmcc_ragflow` 数据库、配置或容器来绕过上游故障。

## 7. 部署与复验条件

真实执行链路已通过；以下仅剩平台部署与运行中 API 的复验：

1. 为评测平台 `.env` 设置 `EVAL_MASTER_KEY`（`openssl rand -base64 32`），重新构建并部署 API。
2. 注册 Target，执行 `POST /probe`，确认 `health_status=ok`。
3. 使用数据集样本调用 `POST /execute`，验收 `answer` 非空、`reference_chunks` 非空、`knowledge` 与 `retrieval_rankings` 存在且未伪造。
4. 当前环境已完成第 2、3 步的等价验证：直接使用 `LegacyGoChatAdapter` 和真实 Token 调用 Go API，未经过运行中的 9333 API。

## 8. 边界

- 未修改 `cmcc_ragflow` 源码、数据库、容器、配置。
- 未重启评测平台 API/Web/Worker/MySQL/Redis/Silo。
- 未迁移历史评测数据。
- 未输出密码、JWT、Token、Cookie 或密文。
- 未提交 `.env` 或任何真实凭据。
