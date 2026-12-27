# RAG Target API 契约（v1）

> 配套：`docs/architecture.md`
> 状态：P0 设计稿，待审核
> 适用：评测平台 ↔ 各版本 Go RAG 服务

---

## 1. 总则

### 1.1 基础信息

| 项 | 约定 |
|---|---|
| Base URL | `https://<rag-host>:<port>/api/v1/eval-target` |
| 协议 | HTTPS（生产强制）；HTTP 仅限本地开发 |
| 编码 | UTF-8 |
| 请求/响应 | `application/json` |
| 时间 | ISO 8601 UTC，如 `2026-12-04T08:30:00Z` |
| ID | 不透明字符串，≤128 字符；平台不得解析其结构 |
| 分页 | `page`（从 1 开始）、`page_size`（默认 20，最大 100） |
| 幂等 | 执行接口以 `request_id` 为幂等键 |
| 追踪 | 请求头 `X-Request-Id`；响应回显 `trace_id` |

### 1.2 统一响应包

与现有 RAGFlow 风格保持一致：

```json
{
  "code": 0,
  "message": "success",
  "data": {}
}
```

- `code=0` 表示成功；非 0 为业务错误码。
- HTTP 状态码同时表达语义（400/401/403/404/409/422/429/502/504/500）。
- 失败时 `data` 为 `null`，可带 `details`。

### 1.3 鉴权

```
Authorization: Bearer <eval-target-service-token>
X-Eval-Contract-Version: 1.0        # 可选，平台期望的契约版本
X-Eval-Request-Id: <uuid>           # 可选，链路追踪
```

- Token 为**服务级凭据**，由 RAG 部署方签发，绑定一个租户；不得使用用户 JWT 或用户 `api_token`。
- Token 只允许访问评测所需接口，不允许聊天历史、文档写入、知识库修改。
- 401：缺失/无效 Token；403：Token 无权访问该租户/助手。

### 1.4 错误码

| HTTP | `code` | 含义 | 可重试 |
|---:|---|---|---|
| 400 | `invalid_request` | 参数缺失/格式错误 | 否 |
| 401 | `unauthenticated` | Token 缺失/无效 | 否 |
| 403 | `forbidden` | 无权限访问该资源 | 否 |
| 404 | `chat_not_found` | 助手不存在 | 否 |
| 404 | `kb_not_found` | 知识库不存在 | 否 |
| 404 | `chunk_not_found` | Chunk 不存在 | 否 |
| 409 | `idempotency_conflict` | 同一 `request_id` 不同请求体 | 否 |
| 409 | `request_in_progress` | 同一 `request_id` 正在执行 | 是（稍后重试） |
| 422 | `capability_unsupported` | 目标不支持该能力 | 否 |
| 422 | `invalid_option` | 不支持的选项（如 `store_history=true`） | 否 |
| 429 | `rate_limited` | 超过目标限流 | 是（退避） |
| 502 | `target_upstream_error` | 上游模型/检索错误 | 是（有限） |
| 504 | `target_timeout` | 目标执行超时 | 是（有限） |
| 500 | `internal_error` | 目标内部错误 | 是（有限） |

错误示例：

```json
{
  "code": "capability_unsupported",
  "message": "prompt_context is not supported by this target",
  "data": null,
  "details": {"capability": "prompt_context"}
}
```

> 注意：`code` 既可能是整数（0），也可能是字符串错误码；平台按“`0`/`"0"` 为成功”处理。

---

## 2. 版本与能力发现

### 2.1 `GET /version`

**响应**

```json
{
  "code": 0,
  "message": "success",
  "data": {
    "service_name": "cmcc-ragflow",
    "product_version": "v0.27.2",
    "build_version": "v0.27.2-main-5582125",
    "git_commit": "5582125",
    "build_time": "2026-11-20T10:00:00Z",
    "api_contract_version": "1.0",
    "capabilities": [
      "execute",
      "retrieval_context",
      "prompt_context",
      "retrieval_rankings",
      "token_usage",
      "latency",
      "idempotency",
      "chat_snapshot",
      "kb_version",
      "chunk_lookup"
    ],
    "health": "ok",
    "uptime_s": 86400
  }
}
```

字段说明：

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `service_name` | string | 是 | 产品/部署名称 |
| `product_version` | string | 是 | 产品版本，如 `v0.27.2` |
| `build_version` | string | 是 | 构建版本，建议含分支/流水号 |
| `git_commit` | string | 是 | 完整或短 commit |
| `build_time` | string | 是 | 构建时间 |
| `api_contract_version` | string | 是 | `MAJOR.MINOR` |
| `capabilities` | string[] | 是 | 能力名列表，见 2.2 |
| `health` | string | 是 | `ok` / `degraded` |
| `uptime_s` | number | 否 | 运行时长 |

> 若目标无法提供 `git_commit`/`build_time`，必须返回 `"unavailable"`，不得编造。

### 2.2 `GET /capabilities`

**响应**

```json
{
  "code": 0,
  "data": {
    "api_contract_version": "1.0",
    "capabilities": {
      "execute": {"supported": true},
      "retrieval_context": {"supported": true},
      "prompt_context": {"supported": true},
      "retrieval_rankings": {"supported": true},
      "token_usage": {"supported": false, "reason": "upstream does not expose usage"},
      "latency": {"supported": true},
      "idempotency": {"supported": true},
      "chat_snapshot": {"supported": true},
      "kb_version": {"supported": false, "reason": "index version is not exposed"},
      "chunk_lookup": {"supported": true}
    }
  }
}
```

能力定义：

| 能力 | 含义 | 对评测的影响 |
|---|---|---|
| `execute` | 支持单题执行 | 必需 |
| `retrieval_context` | 返回真实检索 chunk 文本 | `contextual_*` 指标 |
| `prompt_context` | 返回真正进入 Prompt 的 `knowledge` | `faithfulness`；决定 `context_scope=prompt` |
| `retrieval_rankings` | 返回有序检索结果与分数 | `hit_rate/recall/precision/mrr/ndcg` |
| `token_usage` | 返回 Token 用量 | 报告展示；不参与评分 |
| `latency` | 目标侧可计时（平台也会计时） | 性能指标 |
| `idempotency` | 目标识别 `request_id` | 防止重复计费/重复执行 |
| `chat_snapshot` | 提供助手配置快照 | Target Snapshot |
| `kb_version` | 提供索引/文档版本 | 可复现性 |
| `chunk_lookup` | 按 chunk_id 查询 | 金标 chunk 校验 |

**强约束**：业务层不得通过“某字段是否存在”推断能力；必须读取本接口。

---

## 3. 助手（Chat）目录

### 3.1 `GET /chats`

**查询参数**：`page`、`page_size`、`keyword`（可选）。

**响应**

```json
{
  "code": 0,
  "data": {
    "items": [
      {
        "chat_id": "chat_001",
        "name": "客服助手",
        "description": "产品售后问答",
        "updated_at": "2026-11-20T10:00:00Z"
      }
    ],
    "total": 1,
    "page": 1,
    "page_size": 20
  }
}
```

### 3.2 `GET /chats/{chat_id}`

返回**评测所需的配置快照**，不含任何密钥。

```json
{
  "code": 0,
  "data": {
    "chat_id": "chat_001",
    "name": "客服助手",
    "description": "产品售后问答",
    "prompt": "你是产品售后助手，请基于资料回答……",
    "prompt_hash": "sha256:9f2c...",
    "prompt_type": "simple",
    "model": {
      "provider": "openai-compatible",
      "model_name": "qwen2.5-72b",
      "model_ref": "tenant_llm_123"
    },
    "generation": {
      "temperature": 0.1,
      "top_p": 0.9,
      "max_tokens": 2048,
      "presence_penalty": 0.0,
      "frequency_penalty": 0.0
    },
    "retrieval": {
      "kb_ids": ["kb_001"],
      "top_k": 10,
      "top_n": 20,
      "similarity_threshold": 0.2,
      "vector_similarity_weight": 0.7,
      "rerank": {"enabled": true, "model": "bge-reranker-v2"}
    },
    "updated_at": "2026-11-20T10:00:00Z",
    "config_hash": "sha256:7a1b...",
    "unavailable_fields": []
  }
}
```

字段规则：

- `prompt` 可以为 `null`（目标不允许导出 Prompt）；此时 `prompt_hash` 也应为 `null`，并加入 `unavailable_fields`。
- 不允许返回 `api_key`、`secret`、`token`、完整上游 URL 凭据。
- `config_hash` 为规范化 JSON（键排序、去除空白）的 SHA-256。

---

## 4. 知识库与 Chunk

### 4.1 `GET /kbs`

```json
{
  "code": 0,
  "data": {
    "items": [
      {
        "kb_id": "kb_001",
        "name": "产品手册",
        "doc_count": 120,
        "chunk_count": 5400,
        "updated_at": "2026-11-20T10:00:00Z",
        "index_version": "unavailable",
        "config_hash": "sha256:..."
      }
    ],
    "total": 1,
    "page": 1,
    "page_size": 20
  }
}
```

### 4.2 `GET /kbs/{kb_id}`

同单个对象。若无法提供 `index_version`，必须返回 `"unavailable"`。

### 4.3 `GET /chunks/{chunk_id}?kb_id={kb_id}`

```json
{
  "code": 0,
  "data": {
    "chunk_id": "chunk_001",
    "kb_id": "kb_001",
    "document_id": "doc_001",
    "document_name": "产品手册v3.pdf",
    "content": "……",
    "content_hash": "sha256:...",
    "updated_at": "2026-11-20T10:00:00Z"
  }
}
```

- `kb_id` 必填；用于验证“chunk 属于该 KB”。
- 不存在返回 404 `chunk_not_found`。
- 不支持该能力的目标返回 422 `capability_unsupported`，平台将该数据集标记为“无法校验金标 chunk”，而不是判为不存在。

---

## 5. 单题执行

### 5.1 `POST /execute`

**请求**

```json
{
  "request_id": "eval_7d1c9f2a-3b4e-4c5d-9e8f-0a1b2c3d4e5f",
  "chat_id": "chat_001",
  "question": "产品保修期是多久？",
  "options": {
    "include_evidence": true,
    "include_retrieval_rankings": true,
    "store_history": false,
    "stream": false
  },
  "timeout_ms": 60000
}
```

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `request_id` | string | 是 | 8–128 字符；幂等键；建议 `run_id:case_id` |
| `chat_id` | string | 是 | 助手 ID |
| `question` | string | 是 | 单题问题，非空 |
| `options.include_evidence` | bool | 否 | 默认 `true` |
| `options.include_retrieval_rankings` | bool | 否 | 默认 `true` |
| `options.store_history` | bool | 否 | 必须为 `false`；`true` → 422 |
| `options.stream` | bool | 否 | 必须为 `false`；`true` → 422 |
| `timeout_ms` | number | 否 | 目标侧超时建议值；平台另有硬超时 |

**响应**

```json
{
  "code": 0,
  "message": "success",
  "data": {
    "request_id": "eval_7d1c9f2a-3b4e-4c5d-9e8f-0a1b2c3d4e5f",
    "answer": "根据产品手册，整机保修期为 12 个月……",
    "reference": {
      "chunks": [
        {
          "chunk_id": "chunk_001",
          "document_id": "doc_001",
          "document_name": "产品手册v3.pdf",
          "content": "整机保修期为 12 个月……",
          "position": 1
        }
      ]
    },
    "knowledge": "[Document: 产品手册v3.pdf]\n整机保修期为 12 个月……",
    "retrieval_rankings": {
      "k": 10,
      "items": [
        {"chunk_id": "chunk_001", "rank": 1, "score": 0.93, "source": "vector"},
        {"chunk_id": "chunk_009", "rank": 2, "score": 0.81, "source": "keyword"}
      ]
    },
    "token_usage": {
      "prompt_tokens": 1200,
      "completion_tokens": 120,
      "total_tokens": 1320
    },
    "latency_ms": 1250,
    "context_scope": "prompt",
    "target_version": {
      "product_version": "v0.27.2",
      "build_version": "v0.27.2-main-5582125",
      "git_commit": "5582125",
      "api_contract_version": "1.0"
    },
    "capabilities_used": ["retrieval_context", "prompt_context", "retrieval_rankings"],
    "trace_id": "trace_abc123"
  }
}
```

### 5.2 字段语义（不可混淆）

| 字段 | 语义 | 缺失时 |
|---|---|---|
| `answer` | LLM 最终回答 | 空字符串表示失败，必须配 `code!=0` |
| `reference.chunks[]` | 用于答案的引用块，按 Prompt 顺序 | `[]` |
| `knowledge` | **真正进入最终 Prompt 的知识块**，Faithfulness 的唯一权威输入 | `null`；不得用 `reference` 替代 |
| `retrieval_rankings` | 检索阶段的有序结果与分数 | `null` 或 `{"items":[],"k":0}`；能力不支持时必须在 capabilities 声明 |
| `context_scope` | `prompt` / `retrieved` / `none` | 由目标显式返回；平台不推断 |
| `latency_ms` | 目标侧执行耗时 | 平台侧计时兜底，并标注来源 |

### 5.3 执行约束

1. 不创建正式聊天会话（Session/Conversation/Message 均不落库）。
2. 不保存用户聊天历史；`store_history` 只能为 `false`。
3. 不影响 RAG 正常业务数据（不更新会话、不写反馈、不触发推荐）。
4. 每次执行必须有独立 `request_id`。
5. 幂等：同一 `request_id` + 同一请求体，在 TTL 内返回同一结果；不同请求体 → 409。
6. 必须返回实际检索证据；不能返回空壳 `reference`。
7. 必须区分 `retrieved context` 与 `prompt context`；不能静默回退。
8. 不支持的能力必须 422，不得伪造字段。
9. 超时/错误必须使用稳定错误码。
10. 支持独立审计：记录 `request_id`、`chat_id`、状态、耗时；默认不记录问题/答案。

### 5.4 幂等实现建议（Go）

```
key = "eval:exec:" + tenant_id + ":" + request_id
value = {
  request_hash: sha256(canonical_json(body_without_request_id)),
  status: "running" | "completed" | "failed",
  response: {...}   # 仅缓存成功/稳定失败，TTL 1h
}
SET key value NX PX 3600000
```

- 已存在且 `request_hash` 相同：
  - `completed` → 直接返回缓存响应；
  - `running` → 返回 409 `request_in_progress`（或 202 + 重试提示）。
- 已存在且 hash 不同 → 409 `idempotency_conflict`。
- 进程崩溃留下的 `running` 需有租约（如 120s）自动过期。

### 5.5 超时建议

| 层 | 建议值 | 说明 |
|---|---|---|
| 平台连接超时 | 3s | 建连 |
| 平台总超时 | 60s（默认，可配 5–120s） | 必须大于目标内部超时 |
| 目标内部 LLM 超时 | 45s | 留出检索与序列化时间 |
| Worker HTTP 超时 | 90s | 必须大于平台总超时 |

任一层调整都必须同步更新契约测试中的“超时链”断言。

---

## 6. 契约版本管理

### 6.1 版本号

- 格式：`MAJOR.MINOR`（如 `1.0`、`1.3`、`2.0`）。
- `MAJOR`：破坏性变更（删除字段、改变语义、改变错误码）。
- `MINOR`：新增可选字段/新能力/新端点。
- 平台发送 `X-Eval-Contract-Version: 1.0` 表示期望；目标返回实际 `api_contract_version`。
- 主版本不匹配时，平台选择对应 Adapter；无适配器则注册失败。

### 6.2 兼容规则

1. 新增字段必须可选，旧客户端忽略即可。
2. 不得改变既有字段语义（尤其是 `knowledge`、`context_scope`、`retrieval_rankings`）。
3. 不得把“不支持”从 422 改成空数组/空字符串。
4. 错误码字符串稳定；新增错误码属于 MINOR。
5. 删除字段/端点必须升 MAJOR，并保留至少一个 MINOR 周期的弃用提示（`Deprecation`/`Sunset` 响应头）。

### 6.3 适配器

| Adapter | 契约 | 用途 |
|---|---|---|
| `EvalTargetV1Adapter` | 1.x | 新端点 |
| `EvalTargetV2Adapter`（未来） | 2.x | 不兼容演进 |
| `LegacyGoChatAdapter` | 无 | 当前 cmcc_ragflow `chat/completions` 过渡 |

解析规则只在 `AdapterRegistry.resolve()`：

```python
def resolve(descriptor, pinned=None):
    if pinned:
        return REGISTRY[pinned]
    major = descriptor.api_contract_version.split(".")[0]
    if major == "1":
        return EvalTargetV1Adapter()
    if descriptor.legacy_chat_api:
        return LegacyGoChatAdapter()
    raise UnsupportedContract(descriptor.api_contract_version)
```

---

## 7. Legacy 适配器（当前 cmcc_ragflow）

### 7.1 探测

| 步骤 | 请求 | 判定 |
|---|---|---|
| 1 | `GET /api/v1/system/version` | 200 → 记录 `product_version`；无构建信息 |
| 2 | `GET /api/v1/eval-target/version` | 404 → 进入 Legacy |
| 3 | `GET /api/v1/chats?page=1&page_size=1` | 200 → 具备助手目录 |
| 4 | `GET /api/v1/datasets?page=1&page_size=1` | 200 → 具备知识库目录 |

### 7.2 能力映射

| 能力 | Legacy | 实现 |
|---|---|---|
| execute | ✅ | `POST /api/v1/chat/completions` |
| retrieval_context | ✅ | `data.reference.chunks[].content` |
| prompt_context | ⚠️ | 响应含 `knowledge` 时为 true，否则 false |
| retrieval_rankings | ⚠️ | 响应含 `retrieval_rankings` 时为 true |
| token_usage | ⚠️ | 响应含 `token_usage` 时为 true |
| latency | ✅ | 平台计时 |
| idempotency | ❌ | 平台侧单飞 + 去重 |
| chat_snapshot | ✅ | `GET /api/v1/chats/{id}`，字段脱敏 |
| kb_version | ❌ | `unavailable` |
| chunk_lookup | ❌ | `unsupported` |

### 7.3 执行映射

请求：

```json
{
  "chat_id": "chat_001",
  "session_id": "",
  "question": "……",
  "stream": false,
  "store_history": false,
  "pass_all_history_messages": true,
  "include_evidence": true
}
```

响应归一化：

```python
answer = data["answer"]
chunks = data.get("reference", {}).get("chunks", [])
retrieval_context = [c["content"] for c in chunks if c.get("content")]
knowledge = data.get("knowledge")          # 不存在 → None，不得回退为 retrieval
context_scope = "prompt" if "knowledge" in data else "retrieved"
rankings = data.get("retrieval_rankings")
token_usage = data.get("token_usage") or {}
```

错误映射：

| 现状 | 平台错误 |
|---|---|
| HTTP 401/403 | `target_auth_failed`（不重试） |
| answer 以 `**ERROR**` 开头 | `target_upstream_error` |
| 空 answer | `target_empty_answer` |
| 超时 | `target_timeout` |
| 非 2xx | `target_http_<status>` |

> Legacy 只用于过渡。P6 验收要求第二个 Target 使用 v1，不使用 Legacy。

---

## 8. 平台自身 API（前端使用）

Base：`/api/v1`。与 Target API 分离，前端不再访问 RAGFlow 接口。

### 8.1 认证

| 方法 | 路径 | 说明 |
|---|---|---|
| POST | `/auth/login` | 邮箱/密码 → access + refresh |
| POST | `/auth/refresh` | 刷新 |
| POST | `/auth/logout` | 吊销 refresh |
| GET | `/auth/me` | 当前用户/角色/workspace |

### 8.2 Target

| 方法 | 路径 | 说明 |
|---|---|---|
| GET/POST | `/targets` | 列表/注册 |
| GET/PUT/DELETE | `/targets/{target_id}` | 详情/修改/删除（仅删配置） |
| POST | `/targets/{target_id}/test` | 连接 + 认证 + 版本/能力探测 |
| POST | `/targets/{target_id}/probe` | 刷新版本/能力缓存 |
| GET | `/targets/{target_id}/chats` | 助手列表 |
| GET | `/targets/{target_id}/chats/{chat_id}` | 助手配置快照 |
| GET | `/targets/{target_id}/kbs` | 知识库列表 |
| GET | `/targets/{target_id}/kbs/{kb_id}` | 知识库详情 |
| GET | `/targets/{target_id}/chunks/{chunk_id}?kb_id=` | Chunk 校验 |
| POST | `/targets/{target_id}/credentials:rotate` | 轮换凭据 |

### 8.3 数据集

| 方法 | 路径 |
|---|---|
| GET/POST | `/datasets` |
| GET/PUT/DELETE | `/datasets/{dataset_id}` |
| POST/GET | `/datasets/{dataset_id}/versions` |
| GET/DELETE | `/datasets/{dataset_id}/versions/{version_id}` |
| GET | `/datasets/{dataset_id}/versions/{version_id}/samples` |
| GET | `/datasets/{dataset_id}/versions/{version_id}/download` |

### 8.4 Run

| 方法 | 路径 | 说明 |
|---|---|---|
| POST | `/runs` | 创建（含 target_id、chat_id、dataset/version、metrics、judge） |
| GET | `/runs` | 列表/筛选 |
| GET | `/runs/{run_id}` | 详情 |
| POST | `/runs/{run_id}/cancel` | 取消 |
| POST | `/runs/{run_id}/dispatch` | 重新派发（仅未派发） |
| GET | `/runs/{run_id}/cases` | 分页样本 |
| POST/GET | `/runs/{run_id}/report` | 生成/读取最新报告，详见 8.6 |
| GET | `/runs/{run_id}/report/versions` | 报告历史版本 |
| POST | `/runs/compare` | 创建 Baseline/Candidate 对比，详见 8.6 |

**创建 Run 请求示例**

```json
{
  "target_id": "tgt_001",
  "chat_id": "chat_001",
  "dataset_id": "ds_001",
  "version_id": "ver_003",
  "metric_names": ["faithfulness", "answer_relevancy", "hit_rate_at_k"],
  "judge_model_id": "judge_qwen",
  "batch_size": 5,
  "dispatch": true
}
```

**响应要点**

```json
{
  "code": 0,
  "data": {
    "run_id": "run_001",
    "status": "queued",
    "target_snapshot_id": "snap_001",
    "snapshot_status": "complete",
    "case_count": 60,
    "batches": [{"batch_id": "b1", "batch_no": 0, "case_ids": ["c1"]}]
  }
}
```

### 8.5 评分查询（P3.2）

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/runs/{run_id}/scoring` | 评分状态、期望/实际结果数、四类计数 |
| GET | `/runs/{run_id}/metrics/summary` | 按指标聚合：均分、通过率、NA/失败计数 |
| GET | `/runs/{run_id}/metrics` | 分页结果；支持 `metric_name`、`status` 过滤 |
| GET | `/runs/{run_id}/cases/{case_id}/metrics` | 单 Case 全部指标及原因 |
| GET | `/runs/{run_id}/metrics/{metric_name}/cases` | 单指标在各 Case 上的分数 |

结果状态只有：`completed`（真实得分）、`not_applicable`（契约缺字段/不适用）、
`scoring_failed`（指标调用失败）、`execution_failed`（RAG 执行失败）。
`not_applicable`、`scoring_failed`、`execution_failed` 均无 `score`，不得读作 0 分。

Judge 模型由 `eval_judge_model` 配置（`base_url`、`model_name`、加密 `api_key`）；
P3.2 不新增 Judge 管理 HTTP API，Worker 也永远拿不到明文 Key。

### 8.6 报告、分析与对比（P3.3）

| 方法 | 路径 | 权限 | 说明 |
|---|---|---|---|
| POST | `/runs/{run_id}/report` | CREATE | 从持久化结果生成新版本报告 |
| GET | `/runs/{run_id}/report?include_cases=` | VIEW | 读取该 Run 最新报告；可加 `metric_name`/`min_score`/`max_score`/`execution_status` 过滤 Case |
| GET | `/runs/{run_id}/report/versions` | VIEW | 版本、状态、Hash、生成时间 |
| GET | `/reports/{report_id}?include_cases=` | VIEW | 按报告 ID 读取历史版本；支持同样 Case 过滤 |
| GET | `/reports/{report_id}/export?format=json\|html` | VIEW | 导出 JSON 或自包含 HTML |
| POST | `/runs/compare` | CREATE | 创建 Baseline/Candidate 对比及对比报告 |
| GET | `/comparisons/{comparison_id}?include_cases=` | VIEW | 对比详情、兼容性、逐题配对 |
| GET | `/comparisons/{comparison_id}/cases` | VIEW | 分页逐题；支持 `change`、`metric_name` |
| GET | `/comparisons/{comparison_id}/export?format=json\|html` | VIEW | 导出对比 JSON/HTML |
| GET | `/runs/{run_id}/analysis/low-score` | VIEW | 单指标低分 Case；`metric_name`、`threshold`、`order` |
| GET | `/runs/{run_id}/analysis/retrieval` | VIEW | 检索指标、gold/actual/evidence/document ID 与排序证据 |

**报告响应要点**

```json
{
  "report_id": "...",
  "run_id": "...",
  "report_type": "run",
  "report_version": 1,
  "report_status": "ready",
  "summary": {"report_type": "run", "overall": {"overall_avg_score": 0.82}},
  "report_content": {
    "metrics": [{"metric_name": "faithfulness", "mean": 0.91,
                 "scored_count": 5, "not_applicable_count": 0,
                 "scoring_failed_count": 0, "execution_failed_count": 0,
                 "distribution": {"buckets": []}}],
    "execution": {"avg_ms": 11735.6, "p50_ms": 11959.0},
    "data_quality": {"warnings": []},
    "case_index": []
  },
  "case_count": 5,
  "returned_case_count": 5,
  "content_hash": "...",
  "generated_at": "2026-12-07T05:53:22.623Z"
}
```

`report_content.metrics[*].mean` 只统计 `completed` 结果；`overall_avg_score` 是按
completed 结果数加权的跨指标参考值，不是统一质量总分。`not_applicable`、
`scoring_failed`、`execution_failed` 的 `score` 为空，不计 0，也不进入 delta。

报告 Case 过滤（仅在 `include_cases=true` 时生效）：`metric_name` 限定指标；
`min_score`/`max_score` 作用于该指标，未指定指标时任一项 completed 指标满足区间即可；`execution_status` 过滤
`pending|running|completed|failed|canceled`。`case_count` 始终是报告总 Case 数，
`returned_case_count` 是过滤后的数量；分数区间为闭区间，`min_score > max_score`
返回 400。导出接口不使用过滤参数。

**对比请求**

```json
{
  "baseline_run_id": "...",
  "candidate_run_id": "...",
  "comparison_name": "baseline-vs-candidate"
}
```

前置条件：两个 Run 必须属于当前 workspace，且 `dataset_id` 与 `version_id` 完全一致；
否则返回 `409 comparison_incompatible`。`compatibility` 额外记录 Case 覆盖、指标集合、
`rule_version`、Judge 模型差异和 warnings。逐指标 `delta` 只在两侧都 `completed` 的
配对 Case 上计算，并注明 `delta_scope=paired_cases_completed_only`；规则版本不一致时
不给出可比较 delta。

报告与对比均按 `workspace_id` 隔离；跨 workspace 的 ID 读取返回 404。每次生成报告
递增 `report_version`，历史版本不覆盖；导出内容自包含，不依赖前端或对象存储。

---

### 8.7 内部 Worker API

Base：`/api/v1/internal`；鉴权：`X-Eval-Worker-Token`（SHA-256 哈希存库，绑定 workspace）。

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/runs/{run_id}/plan` | 已持久化的 golden、RAG 证据、指标名和 Judge 引用（不含密钥） |
| POST | `/runs/{run_id}/results` | 批量回写指标结果；`(case_result_id, metric_name)` 幂等 |
| POST | `/runs/{run_id}/complete` | 刷新 Run 评分聚合与 `scoring_status` |
| POST | `/runs/{run_id}/heartbeat` | Worker 心跳 |
| POST | `/runs/{run_id}/batches/{batch_id}` | 批次状态更新 |
| POST | `/judge` | OpenAI 兼容 Judge 代理；API 解密 Key 并调用上游 |

约定：

- Worker 从 Redis Streams 消费批次；`plan` 不下发任何 Target Token 或 Judge Key。
- Worker 只读已持久化的 RAG 结果，不重新调用 Target，不覆盖执行证据。
- `results` 的 `rule_version` 必须与 Run 快照一致；已终态结果再次提交返回 `written=0`。
- `complete` 仅在结果数达到 `total_cases × metric_count` 后收敛；有失败结果为 `partial`。
- Judge 代理请求只包含 `judge_model_id`、prompt 和 JSON Schema；明文 Key 不进入 Worker。

---

## 9. JSON Schema 与契约测试

### 9.1 必须提交的 Schema

```
tests/contract/schemas/
├── version.response.json
├── capabilities.response.json
├── chat.response.json
├── kb.response.json
├── chunk.response.json
├── execute.request.json
├── execute.response.json
└── error.response.json
```

### 9.2 测试矩阵

| 用例 | 断言 |
|---|---|
| `version` 正常 | 字段齐全，版本格式合法 |
| `capabilities` 缺能力 | 422 带 `details.capability` |
| `execute` 正常 | answer/context/knowledge/rankings 映射正确 |
| `execute` 无 knowledge | `context_scope=retrieved`，不伪造 |
| `execute` 空 answer | 非 0 错误码 |
| `execute` `**ERROR**` | `target_upstream_error` |
| `execute` 同 request_id 同 body | 返回同一结果，目标只执行一次 |
| `execute` 同 request_id 不同 body | 409 |
| `execute` `store_history=true` | 422 |
| `chats` 不存在 | 404 |
| `chunks` 不属于 kb | 404 |
| 旧版本无 `/eval-target` | 自动选择 Legacy |
| 未知主版本 | `unsupported_contract` |

### 9.3 Provider 侧测试（Go）

- `httptest` 覆盖每个 handler 的成功/失败。
- 执行接口断言：不创建 session、不写 message、不更新 chat 统计。
- 幂等并发测试：10 个并发同 `request_id`，只执行一次。
- 审计日志脱敏测试：不出现 question/answer/api_key。

---

## 10. Go 实现清单（cmcc_ragflow）

### 10.1 路由

```go
evalTarget := v1.Group("/eval-target")
evalTarget.Use(middleware.EvalTargetAuth())
{
    evalTarget.GET("/version", h.Version)
    evalTarget.GET("/capabilities", h.Capabilities)
    evalTarget.GET("/chats", h.ListChats)
    evalTarget.GET("/chats/:chat_id", h.GetChat)
    evalTarget.GET("/kbs", h.ListKBs)
    evalTarget.GET("/kbs/:kb_id", h.GetKB)
    evalTarget.GET("/chunks/:chunk_id", h.GetChunk)
    evalTarget.POST("/execute", h.Execute)
}
```

### 10.2 版本注入

```bash
go build -ldflags "\
  -X ragflow/internal/common.BuildVersion=${BUILD_VERSION} \
  -X ragflow/internal/common.GitCommit=${GIT_COMMIT} \
  -X ragflow/internal/common.BuildTime=${BUILD_TIME}"
```

`/api/v1/system/version` 保留原行为；`/eval-target/version` 返回结构化信息。

### 10.3 服务凭据

首版：

```
EVAL_TARGET_SERVICE_TOKEN_SHA256=<sha256>
EVAL_TARGET_TENANT_ID=<tenant-id>
EVAL_TARGET_ENABLED=true
```

- 中间件比较 `sha256(Bearer token)`；常量时间比较。
- 后续可迁移到 `eval_target_service_token` 表，支持多 Token/轮换。
- 禁止复用 `api_token` 表。

### 10.4 执行实现

1. 解析并校验请求；`store_history=true` / `stream=true` → 422。
2. 校验 `chat_id` 归属 `EVAL_TARGET_TENANT_ID`。
3. 幂等检查（Redis）。
4. 调用内部聊天管道：
   - `stream=false`；
   - 不创建 Session/Conversation/Message；
   - 注入 `includeEvidence=true`；
   - 关闭推荐/反馈/统计副作用。
5. 组装响应：`answer`、`reference.chunks`、`knowledge`、`retrieval_rankings`、`token_usage`、`latency_ms`、`context_scope`。
6. 写审计日志（结构化，不含问答内容）。
7. 缓存幂等结果（TTL 1h）。

### 10.5 能力声明

```go
var capabilities = map[string]Capability{
    "execute":            {Supported: true},
    "retrieval_context":  {Supported: true},
    "prompt_context":     {Supported: true},
    "retrieval_rankings": {Supported: true},
    "token_usage":        {Supported: tokenUsageAvailable},
    "latency":            {Supported: true},
    "idempotency":        {Supported: true},
    "chat_snapshot":      {Supported: true},
    "kb_version":         {Supported: false, Reason: "index version is not exposed"},
    "chunk_lookup":       {Supported: true},
}
```

---

## 11. 安全与隐私

1. 响应中不得出现模型 `api_key`、内部 URL 凭据、数据库连接串。
2. `prompt` 可返回，但平台侧必须加密存储、按权限展示；若目标不允许导出，返回 `null`。
3. 审计默认只记录元数据；如需记录问题文本，必须单独开关并告知。
4. 所有错误信息截断 500 字符，避免把上游响应体（可能含敏感内容）直接透传。
5. 目标侧对 `request_id` 做长度/字符校验，防止日志注入。

---

## 12. 与现有接口的关系

| 现有接口 | 新契约 | 处理 |
|---|---|---|
| `POST /api/v1/chat/completions` | `POST /eval-target/execute` | 保留；新端点复用内部管道，不复用用户鉴权 |
| `GET /api/v1/chats/{id}` | `GET /eval-target/chats/{id}` | 保留；新端点脱敏并补 `config_hash` |
| `GET /api/v1/datasets` | `GET /eval-target/kbs` | 保留；新端点补 `index_version`/`config_hash` |
| `POST /api/v1/retrieval` | `GET /eval-target/chunks/{id}` | 保留；新端点按 chunk_id 精确查询 |
| `GET /api/v1/system/version` | `GET /eval-target/version` | 保留；新端点返回结构化构建信息 |

> 不在旧接口上叠加评测语义，避免影响正常聊天业务。
