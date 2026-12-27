# 独立评测平台数据库设计

> 配套：`docs/architecture.md`、`docs/migration-plan.md`
> 状态：P0 设计稿，待审核
> 数据库：MySQL 8.0，独立库 `rag_eval`，独立账号，独立迁移

> **P1.2 落地说明**：实际可执行 DDL 位于 `migrations/0000_schema_migration.sql` … `0018_eval_audit_log.sql`。P1.2 为 21 个语义明确的 JSON 字段补充了显式命名 `CHECK (JSON_VALID(...))`，未改变字段名、类型、默认值和索引；未创建 `eval_legacy_map`、`migration_checkpoint`。逐表审查、JSON 约束矩阵和与本文 DDL 的差异见 `docs/p1.2-schema-review.md`。
>
> **P3.3 落地说明**：新增 `0019_eval_report.sql` 与 `0020_eval_run_comparison.sql`，用于版本化报告和 Baseline/Candidate 对比；当前实际表数为 21（含 `schema_migration`）。旧 P1.2 文档中的“19 张表”是 P3.3 前的历史快照。

---

## 1. 设计原则

1. **完全独立**：不引用 `rag_flow` 任何表、视图、外键或存储过程。
2. **可迁移**：主键沿用 32 位十六进制 UUID，便于从旧库原样搬运；时间字段由旧 `BIGINT epoch` 转为 `DATETIME(3)` UTC。
3. **不可变快照**：Run 创建时固化 Target/助手/知识库/数据集/指标规则；历史 Run 不随配置变化。
4. **隔离键**：所有 Target 相关对象必须带 `target_id`；唯一约束包含 `target_id`，禁止只靠 `chat_id`/`kb_id`。
5. **显式未知**：目标不提供的版本/配置写 `NULL` + `unavailable_fields`，不猜测。
6. **安全**：凭据、Judge Key、Prompt 快照均加密；API 永不回显明文。
7. **审计**：配置变更、凭据轮换、Run 操作、Target 调用均留痕（默认不含问答内容）。
8. **不过度设计**：不引入外键级联、分区表、JSON 生成列；当前数据量（54 Run / 402 Case / 1359 Metric）用普通索引即可。

---

## 2. 实体关系

```
workspace 1─┬─< platform_user
            ├─< platform_api_key
            ├─< eval_target ──1 eval_target_credential
            ├─< eval_dataset ──< eval_dataset_version ──< eval_dataset_sample
            ├─< eval_judge_model
            ├─< eval_run ──1 eval_target_snapshot
            │        ├─< eval_run_batch
            │        ├─< eval_case_result ──< eval_metric_result
            │        ├─< eval_report (run 报告，版本化)
            │        └─< eval_run_comparison ──1 eval_report (对比报告)
            ├─< eval_worker_credential
            └─< eval_audit_log
```

说明：

- 逻辑外键由应用层维护，不建数据库外键，避免迁移/回滚时的级联锁定。
- `eval_run` 与 `eval_target_snapshot` 一对一；快照删除受 Run 约束，实际不删除。
- `eval_case_result` 唯一键 `(run_id, case_id)`；`eval_metric_result` 唯一键 `(case_result_id, metric_name)`。

---

## 3. 通用约定

| 项 | 约定 |
|---|---|
| 字符集 | `utf8mb4` / `utf8mb4_0900_ai_ci` |
| 引擎 | InnoDB |
| 主键 | `CHAR(32)`，UUID hex（无连字符） |
| 时间 | `DATETIME(3)`，UTC；应用层格式化 |
| 布尔 | `TINYINT(1)` |
| 金额/分数 | `DOUBLE`（指标分） |
| 大文本 | `MEDIUMTEXT`（≤16MB）；超大 JSON 用 `LONGTEXT` |
| JSON | 以 `LONGTEXT` 保存原文，避免 MySQL JSON 归一化改变字节；关键字段加 `CHECK (json_valid(...))` |
| 软删除 | 仅数据集使用 `deleted_at`；Run/Case/Metric 不删除 |
| 命名 | 小写下划线；索引 `idx_`，唯一 `uk_` |

> 为什么不用 MySQL `JSON` 类型：现有数据是 `LONGTEXT`，且 Prompt/检索排名需要逐字节保真；`JSON` 会重排键、规范化空白，影响 hash 与迁移校验。查询需求以 Run/Case 维度为主，不需要 JSON 路径索引。

---

## 4. 认证与工作区

### 4.1 `workspace`

```sql
CREATE TABLE workspace (
  id            CHAR(32)     NOT NULL,
  name          VARCHAR(128) NOT NULL,
  slug          VARCHAR(64)  NOT NULL,
  status        TINYINT(1)   NOT NULL DEFAULT 1,
  created_at    DATETIME(3)  NOT NULL,
  updated_at    DATETIME(3)  NOT NULL,
  PRIMARY KEY (id),
  UNIQUE KEY uk_workspace_slug (slug)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
```

首版只创建一个 `default` workspace；迁移时旧 `tenant_id` 写入各表的 `legacy_tenant_id`，便于追溯。

### 4.2 `platform_user`

```sql
CREATE TABLE platform_user (
  id             CHAR(32)     NOT NULL,
  workspace_id   CHAR(32)     NOT NULL,
  email          VARCHAR(255) NOT NULL,
  display_name   VARCHAR(128) NOT NULL,
  password_hash  VARCHAR(255) NOT NULL,          -- Argon2id
  role           VARCHAR(16)  NOT NULL DEFAULT 'viewer', -- admin|editor|viewer
  status         TINYINT(1)   NOT NULL DEFAULT 1,
  last_login_at  DATETIME(3)  NULL,
  created_at     DATETIME(3)  NOT NULL,
  updated_at     DATETIME(3)  NOT NULL,
  PRIMARY KEY (id),
  UNIQUE KEY uk_user_email (workspace_id, email),
  KEY idx_user_role (workspace_id, role)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
```

### 4.3 `platform_api_key`

```sql
CREATE TABLE platform_api_key (
  id           CHAR(32)     NOT NULL,
  workspace_id CHAR(32)     NOT NULL,
  user_id      CHAR(32)     NOT NULL,
  name         VARCHAR(128) NOT NULL,
  key_prefix   VARCHAR(12)  NOT NULL,            -- 仅用于展示，如 evk_ab12
  key_hash     CHAR(64)     NOT NULL,            -- sha256
  role         VARCHAR(16)  NOT NULL DEFAULT 'viewer',
  enabled      TINYINT(1)   NOT NULL DEFAULT 1,
  expires_at   DATETIME(3)  NULL,
  last_used_at DATETIME(3)  NULL,
  created_at   DATETIME(3)  NOT NULL,
  PRIMARY KEY (id),
  UNIQUE KEY uk_api_key_hash (key_hash),
  KEY idx_api_key_workspace (workspace_id, enabled)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
```

### 4.4 `platform_refresh_token`

```sql
CREATE TABLE platform_refresh_token (
  id          CHAR(32)     NOT NULL,
  user_id     CHAR(32)     NOT NULL,
  token_hash  CHAR(64)     NOT NULL,
  expires_at  DATETIME(3)  NOT NULL,
  revoked_at  DATETIME(3)  NULL,
  ip          VARCHAR(64)  NULL,
  user_agent  VARCHAR(255) NULL,
  created_at  DATETIME(3)  NOT NULL,
  PRIMARY KEY (id),
  UNIQUE KEY uk_refresh_hash (token_hash),
  KEY idx_refresh_user (user_id, revoked_at)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
```

---

## 5. Target 管理

### 5.1 `eval_target`

```sql
CREATE TABLE eval_target (
  id                CHAR(32)     NOT NULL,
  workspace_id      CHAR(32)     NOT NULL,
  name              VARCHAR(128) NOT NULL,
  description       VARCHAR(512) NULL,
  base_url          VARCHAR(512) NOT NULL,
  adapter_name      VARCHAR(64)  NULL,            -- 为空=自动解析
  auth_type         VARCHAR(32)  NOT NULL DEFAULT 'service_token', -- service_token|legacy_api_token
  contract_version  VARCHAR(16)  NULL,            -- 最近探测/固定版本
  enabled           TINYINT(1)   NOT NULL DEFAULT 1,
  verify_tls        TINYINT(1)   NOT NULL DEFAULT 1,
  timeout_ms        INT          NOT NULL DEFAULT 60000,
  max_concurrency   INT          NOT NULL DEFAULT 4,
  health_status     VARCHAR(16)  NOT NULL DEFAULT 'unknown', -- ok|degraded|unreachable|unknown
  last_probe_at     DATETIME(3)  NULL,
  last_probe_error  VARCHAR(512) NULL,
  product_version   VARCHAR(64)  NULL,
  build_version     VARCHAR(128) NULL,
  git_commit        VARCHAR(64)  NULL,
  capabilities_json LONGTEXT     NULL,
  created_by        CHAR(32)     NOT NULL,
  created_at        DATETIME(3)  NOT NULL,
  updated_at        DATETIME(3)  NOT NULL,
  PRIMARY KEY (id),
  UNIQUE KEY uk_target_name (workspace_id, name),
  KEY idx_target_enabled (workspace_id, enabled),
  KEY idx_target_health (health_status)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
```

`capabilities_json` 只作为“最近一次探测缓存”，不是 Run 的依据；Run 使用 Snapshot。

### 5.2 `eval_target_credential`

```sql
CREATE TABLE eval_target_credential (
  id              CHAR(32)     NOT NULL,
  target_id       CHAR(32)     NOT NULL,
  credential_type VARCHAR(32)  NOT NULL,          -- service_token|legacy_api_token
  ciphertext      MEDIUMTEXT   NOT NULL,          -- v1:<key_id>:<base64>
  key_id          VARCHAR(32)  NOT NULL,
  fingerprint     CHAR(16)     NOT NULL,          -- sha256 前 16 位，用于审计
  rotated_at      DATETIME(3)  NOT NULL,
  created_at      DATETIME(3)  NOT NULL,
  PRIMARY KEY (id),
  UNIQUE KEY uk_target_cred (target_id, credential_type)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
```

加密格式：

```
v1:<key_id>:<base64( nonce(12B) || ciphertext || tag(16B) )>
```

- 算法：AES-256-GCM。
- 主密钥：`EVAL_MASTER_KEY`（32 字节 base64）或 KMS。
- 轮换：`scripts/rotate_master_key.py` 逐条解密/重加密，保留 `key_id` 版本。
- 任何 API 响应只返回 `fingerprint`，不返回 `ciphertext`。

### 5.3 `eval_target_snapshot`

```sql
CREATE TABLE eval_target_snapshot (
  id                  CHAR(32)     NOT NULL,
  run_id              CHAR(32)     NOT NULL,
  workspace_id        CHAR(32)     NOT NULL,
  target_id           CHAR(32)     NOT NULL,
  target_name         VARCHAR(128) NOT NULL,
  base_url_display    VARCHAR(512) NOT NULL,      -- 脱敏后的地址（去掉 userinfo/query）
  product_version     VARCHAR(64)  NULL,
  build_version       VARCHAR(128) NULL,
  git_commit          VARCHAR(64)  NULL,
  api_contract_version VARCHAR(16) NULL,
  capabilities_json   LONGTEXT     NULL,
  chat_id             VARCHAR(128) NULL,
  assistant_name      VARCHAR(128) NULL,
  prompt_ciphertext   MEDIUMTEXT   NULL,
  prompt_key_id       VARCHAR(32)  NULL,
  prompt_hash         CHAR(71)     NULL,          -- sha256:...
  model_json          LONGTEXT     NULL,
  generation_json     LONGTEXT     NULL,
  retrieval_json      LONGTEXT     NULL,
  kbs_json            LONGTEXT     NULL,
  config_hash         CHAR(71)     NULL,
  dataset_hash        CHAR(71)     NULL,
  metric_rule_versions LONGTEXT    NULL,
  judge_snapshot      LONGTEXT     NULL,
  platform_version    VARCHAR(32)  NULL,
  snapshot_status     VARCHAR(16)  NOT NULL,      -- complete|partial|unavailable
  unavailable_fields  LONGTEXT     NULL,          -- JSON array
  snapshot_origin     VARCHAR(16)  NOT NULL DEFAULT 'live', -- live|legacy_import
  captured_at         DATETIME(3)  NOT NULL,
  PRIMARY KEY (id),
  UNIQUE KEY uk_snapshot_run (run_id),
  KEY idx_snapshot_target (target_id, captured_at)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
```

规则：

- `prompt_ciphertext` 与 `prompt_hash` 同时存在或同时为 `NULL`。
- `unavailable_fields` 示例：`["target.git_commit","chat.prompt","kbs[0].index_version"]`。
- 历史导入的 Run 使用 `snapshot_origin=legacy_import`、`snapshot_status=partial`，不得伪造成 `complete`。

---

## 6. 数据集

### 6.1 `eval_dataset`

```sql
CREATE TABLE eval_dataset (
  id                CHAR(32)     NOT NULL,
  workspace_id      CHAR(32)     NOT NULL,
  name              VARCHAR(128) NOT NULL,
  description       VARCHAR(512) NULL,
  latest_version_no INT          NOT NULL DEFAULT 0,
  version_count     INT          NOT NULL DEFAULT 0,
  sample_count      INT          NOT NULL DEFAULT 0,
  status            TINYINT(1)   NOT NULL DEFAULT 1,
  legacy_tenant_id  CHAR(32)     NULL,
  created_by        CHAR(32)     NOT NULL,
  created_at        DATETIME(3)  NOT NULL,
  updated_at        DATETIME(3)  NOT NULL,
  deleted_at        DATETIME(3)  NULL,
  active_key        VARCHAR(128) GENERATED ALWAYS AS (IF(deleted_at IS NULL, name, NULL)) STORED,
  PRIMARY KEY (id),
  UNIQUE KEY uk_dataset_name (workspace_id, active_key),
  KEY idx_dataset_status (workspace_id, status)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
```

> `active_key` 生成列：活跃数据集为 `name`（非 NULL，受唯一约束），软删除后为 `NULL`（MySQL 允许多个 NULL），因此既可保证活跃同名唯一，又允许删除后重建同名数据集。

### 6.2 `eval_dataset_version`

```sql
CREATE TABLE eval_dataset_version (
  id                 CHAR(32)     NOT NULL,
  dataset_id         CHAR(32)     NOT NULL,
  workspace_id       CHAR(32)     NOT NULL,
  version_no         INT          NOT NULL,
  file_name          VARCHAR(255) NOT NULL,
  file_format        VARCHAR(16)  NOT NULL,       -- jsonl|json|csv
  file_hash          CHAR(64)     NOT NULL,       -- 上传字节 sha256
  file_size          BIGINT       NOT NULL DEFAULT 0,
  storage_bucket     VARCHAR(128) NOT NULL,
  storage_key        VARCHAR(512) NOT NULL,
  dataset_hash       CHAR(71)     NULL,           -- 样本规范化后的 sha256
  total_rows         INT          NOT NULL DEFAULT 0,
  valid_rows         INT          NOT NULL DEFAULT 0,
  invalid_rows       INT          NOT NULL DEFAULT 0,
  warning_count      INT          NOT NULL DEFAULT 0,
  import_status      VARCHAR(16)  NOT NULL DEFAULT 'success', -- success|partial
  validation_summary LONGTEXT     NULL,
  comment            VARCHAR(512) NULL,
  legacy_version_id  CHAR(32)     NULL,
  created_by         CHAR(32)     NOT NULL,
  created_at         DATETIME(3)  NOT NULL,
  PRIMARY KEY (id),
  UNIQUE KEY uk_version_no (dataset_id, version_no),
  KEY idx_version_hash (dataset_id, file_hash),
  KEY idx_version_legacy (legacy_version_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
```

不可变：版本行创建后不更新（`comment` 允许，但不得改变 `file_hash/dataset_hash`）。

### 6.3 `eval_dataset_sample`

```sql
CREATE TABLE eval_dataset_sample (
  id                  CHAR(32)     NOT NULL,
  dataset_id          CHAR(32)     NOT NULL,
  version_id          CHAR(32)     NOT NULL,
  workspace_id        CHAR(32)     NOT NULL,
  seq                 INT          NOT NULL,
  sample_id           VARCHAR(255) NOT NULL,
  input               MEDIUMTEXT   NOT NULL,
  expected_output     MEDIUMTEXT   NULL,
  context             LONGTEXT     NULL,          -- JSON array（人类参考答案）
  additional_metadata LONGTEXT     NULL,          -- JSON object（gold_chunk_ids 等）
  raw_json            LONGTEXT     NULL,
  warnings            LONGTEXT     NULL,
  content_hash        CHAR(64)     NULL,          -- 规范化样本 sha256
  PRIMARY KEY (id),
  UNIQUE KEY uk_sample_seq (version_id, seq),
  UNIQUE KEY uk_sample_id (version_id, sample_id),
  KEY idx_sample_dataset (dataset_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
```

### 6.4 `eval_dataset_import_log`

```sql
CREATE TABLE eval_dataset_import_log (
  id           CHAR(32)     NOT NULL,
  dataset_id   CHAR(32)     NOT NULL,
  workspace_id CHAR(32)     NOT NULL,
  version_id   CHAR(32)     NULL,
  action       VARCHAR(32)  NOT NULL DEFAULT 'upload', -- upload|delete_version
  file_name    VARCHAR(255) NULL,
  file_hash    CHAR(64)     NULL,
  file_size    BIGINT       NOT NULL DEFAULT 0,
  status       VARCHAR(16)  NOT NULL DEFAULT 'success', -- success|partial|failed|duplicate
  message      VARCHAR(512) NULL,
  detail       LONGTEXT     NULL,
  created_by   CHAR(32)     NOT NULL,
  created_at   DATETIME(3)  NOT NULL,
  PRIMARY KEY (id),
  KEY idx_import_dataset (dataset_id, status),
  KEY idx_import_hash (file_hash)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
```

---

## 7. 评测任务

### 7.1 `eval_run`

```sql
CREATE TABLE eval_run (
  id                    CHAR(32)     NOT NULL,
  workspace_id          CHAR(32)     NOT NULL,
  target_id             CHAR(32)     NOT NULL,
  target_snapshot_id    CHAR(32)     NULL,
  dataset_id            CHAR(32)     NOT NULL,
  version_id            CHAR(32)     NOT NULL,
  chat_id               VARCHAR(128) NOT NULL,
  adapter_name          VARCHAR(64)  NOT NULL,     -- eval_target_v1|legacy_go_chat|legacy_python_history
  contract_version      VARCHAR(16)  NULL,
  judge_model_id        CHAR(32)     NULL,
  judge_model_snapshot  LONGTEXT     NULL,
  metric_names          LONGTEXT     NULL,
  metric_rule_versions  LONGTEXT     NULL,
  status                VARCHAR(24)  NOT NULL DEFAULT 'pending',
  case_count            INT          NOT NULL DEFAULT 0,
  completed_count       INT          NOT NULL DEFAULT 0,
  not_applicable_count  INT          NOT NULL DEFAULT 0,
  scoring_failed_count  INT          NOT NULL DEFAULT 0,
  execution_failed_count INT         NOT NULL DEFAULT 0,
  case_ids              LONGTEXT     NULL,
  batch_size            INT          NOT NULL DEFAULT 5,
  total_cases           INT          NOT NULL DEFAULT 0,
  finished_cases        INT          NOT NULL DEFAULT 0,
  successful_cases      INT          NOT NULL DEFAULT 0,
  failed_cases          INT          NOT NULL DEFAULT 0,
  pending_cases         INT          NOT NULL DEFAULT 0,
  progress              DECIMAL(5,4) NOT NULL DEFAULT 0.0000,
  started_at            DATETIME(3)  NULL,
  finished_at           DATETIME(3)  NULL,
  heartbeat_at          DATETIME(3)  NULL,
  cancel_requested_at   DATETIME(3)  NULL,
  worker_id             VARCHAR(128) NULL,
  dispatch              LONGTEXT     NULL,
  error                 LONGTEXT     NULL,
  extra                 LONGTEXT     NULL,
  legacy_run_id         CHAR(32)     NULL,
  legacy_tenant_id      CHAR(32)     NULL,
  rerunnable            TINYINT(1)   NOT NULL DEFAULT 1,
  created_by            CHAR(32)     NOT NULL,
  created_at            DATETIME(3)  NOT NULL,
  updated_at            DATETIME(3)  NOT NULL,
  PRIMARY KEY (id),
  UNIQUE KEY uk_run_legacy (legacy_run_id),
  KEY idx_run_workspace (workspace_id, created_at),
  KEY idx_run_target (target_id, status),
  KEY idx_run_status (status)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
```

状态机与旧系统一致：

```
pending → queued → running → completed|partial|failed
                    ↘ cancel_requested → canceled
```

### 7.2 `eval_run_batch`

```sql
CREATE TABLE eval_run_batch (
  id           CHAR(32)     NOT NULL,
  run_id       CHAR(32)     NOT NULL,
  workspace_id CHAR(32)     NOT NULL,
  batch_no     INT          NOT NULL,
  case_ids     LONGTEXT     NOT NULL,
  status       VARCHAR(24)  NOT NULL DEFAULT 'pending',
  attempt      INT          NOT NULL DEFAULT 0,
  message_id   VARCHAR(64)  NULL,
  dispatched_at DATETIME(3) NULL,
  finished_at  DATETIME(3)  NULL,
  error        LONGTEXT     NULL,
  created_at   DATETIME(3)  NOT NULL,
  updated_at   DATETIME(3)  NOT NULL,
  PRIMARY KEY (id),
  UNIQUE KEY uk_batch_no (run_id, batch_no),
  KEY idx_batch_status (run_id, status)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
```

### 7.3 `eval_case_result`

```sql
CREATE TABLE eval_case_result (
  id                CHAR(32)     NOT NULL,
  run_id            CHAR(32)     NOT NULL,
  workspace_id      CHAR(32)     NOT NULL,
  target_id         CHAR(32)     NOT NULL,
  case_id           VARCHAR(255) NOT NULL,
  question          MEDIUMTEXT   NULL,
  expected_output   MEDIUMTEXT   NULL,
  actual_output     MEDIUMTEXT   NULL,
  golden_context    LONGTEXT     NULL,
  retrieval_context LONGTEXT     NULL,
  evidence_knowledge MEDIUMTEXT  NULL,
  evidence_chunks   LONGTEXT     NULL,
  execution_status  VARCHAR(32)  NOT NULL DEFAULT 'pending',
  failure_kind      VARCHAR(16)  NULL,            -- error|timeout|NULL
  case_status       VARCHAR(24)  NOT NULL DEFAULT 'pending',
  batch_no          INT          NOT NULL DEFAULT 0,
  attempt           INT          NOT NULL DEFAULT 0,
  execution_hash    CHAR(64)     NULL,
  target_request_id VARCHAR(128) NULL,
  target_http_status INT         NULL,
  target_trace_id   VARCHAR(128) NULL,
  latency_ms        INT          NOT NULL DEFAULT 0,
  error_message     LONGTEXT     NULL,
  extra             LONGTEXT     NULL,
  finished_at       DATETIME(3)  NULL,
  created_at        DATETIME(3)  NOT NULL,
  updated_at        DATETIME(3)  NOT NULL,
  PRIMARY KEY (id),
  UNIQUE KEY uk_case (run_id, case_id),
  KEY idx_case_status (run_id, case_status),
  KEY idx_case_exec_hash (execution_hash)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
```

### 7.4 `eval_metric_result`

```sql
CREATE TABLE eval_metric_result (
  id              CHAR(32)     NOT NULL,
  run_id          CHAR(32)     NOT NULL,
  case_result_id  CHAR(32)     NOT NULL,
  workspace_id    CHAR(32)     NOT NULL,
  metric_name     VARCHAR(64)  NOT NULL,
  metric_group    VARCHAR(16)  NOT NULL DEFAULT 'deepeval',
  score           DOUBLE       NULL,
  threshold       DOUBLE       NULL,
  passed          TINYINT(1)   NULL,
  reason          LONGTEXT     NULL,
  status          VARCHAR(32)  NOT NULL DEFAULT 'completed',
  attempt         INT          NOT NULL DEFAULT 0,
  judge_model     VARCHAR(128) NULL,
  rule_version    VARCHAR(32)  NULL,
  context_source  VARCHAR(16)  NULL,              -- knowledge|chunks|none|rankings
  error_message   LONGTEXT     NULL,
  extra           LONGTEXT     NULL,
  created_at      DATETIME(3)  NOT NULL,
  updated_at      DATETIME(3)  NOT NULL,
  PRIMARY KEY (id),
  UNIQUE KEY uk_metric (case_result_id, metric_name),
  KEY idx_metric_run (run_id, metric_name)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
```

---

## 8. Judge、Worker 与审计

### 8.1 `eval_judge_model`

```sql
CREATE TABLE eval_judge_model (
  id                 CHAR(32)     NOT NULL,
  workspace_id       CHAR(32)     NOT NULL,
  name               VARCHAR(128) NOT NULL,
  provider           VARCHAR(64)  NOT NULL DEFAULT 'openai-compatible',
  base_url           VARCHAR(512) NOT NULL,
  model_name         VARCHAR(128) NOT NULL,
  api_key_ciphertext MEDIUMTEXT   NULL,
  key_id             VARCHAR(32)  NULL,
  params             LONGTEXT     NULL,           -- {"temperature":0,"max_tokens":8192}
  enabled            TINYINT(1)   NOT NULL DEFAULT 1,
  created_at         DATETIME(3)  NOT NULL,
  updated_at         DATETIME(3)  NOT NULL,
  PRIMARY KEY (id),
  UNIQUE KEY uk_judge_name (workspace_id, name)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
```

> Worker 不读取此表；plan 只下发 `judge_model_ref`，由 eval-api 代理调用或在 5 分钟短时 token 下直连。

### 8.2 `eval_worker_credential`

```sql
CREATE TABLE eval_worker_credential (
  id                CHAR(32)     NOT NULL,
  workspace_id      CHAR(32)     NOT NULL,
  name              VARCHAR(128) NOT NULL,
  token_hash        CHAR(64)     NOT NULL,
  enabled           TINYINT(1)   NOT NULL DEFAULT 1,
  note              VARCHAR(255) NULL,
  last_seen_at      DATETIME(3)  NULL,
  legacy_credential TINYINT(1)   NOT NULL DEFAULT 0,
  created_by        CHAR(32)     NOT NULL,
  created_at        DATETIME(3)  NOT NULL,
  PRIMARY KEY (id),
  UNIQUE KEY uk_worker_hash (token_hash),
  KEY idx_worker_enabled (enabled, name)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
```

迁移时保留原 `token_hash`（同为 SHA-256），标记 `legacy_credential=1`，并要求 30 天内轮换。

### 8.3 `eval_audit_log`

```sql
CREATE TABLE eval_audit_log (
  id            BIGINT       NOT NULL AUTO_INCREMENT,
  workspace_id  CHAR(32)     NOT NULL,
  actor_id      CHAR(32)     NULL,
  actor_type    VARCHAR(16)  NOT NULL DEFAULT 'user', -- user|api_key|worker|system
  action        VARCHAR(64)  NOT NULL,
  resource_type VARCHAR(32)  NULL,
  resource_id   VARCHAR(128) NULL,
  target_id     CHAR(32)     NULL,
  run_id        CHAR(32)     NULL,
  detail        LONGTEXT     NULL,                -- 已脱敏
  ip            VARCHAR(64)  NULL,
  user_agent    VARCHAR(255) NULL,
  created_at    DATETIME(3)  NOT NULL,
  PRIMARY KEY (id),
  KEY idx_audit_ws (workspace_id, created_at),
  KEY idx_audit_action (action, created_at),
  KEY idx_audit_target (target_id, created_at)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
```

保留策略：默认 180 天，定时归档/清理；不得记录问题、答案、Token 明文。

### 8.4 `eval_report`（P3.3）

```sql
CREATE TABLE eval_report (
  id              CHAR(32)     NOT NULL,
  workspace_id    CHAR(32)     NOT NULL,
  run_id          CHAR(32)     NOT NULL,
  comparison_id   CHAR(32)     NULL,
  report_type     VARCHAR(16)  NOT NULL DEFAULT 'run', -- run|comparison
  report_version  INT          NOT NULL,
  report_status   VARCHAR(16)  NOT NULL DEFAULT 'ready',
  summary         LONGTEXT     NOT NULL,
  report_content  LONGTEXT     NOT NULL,
  content_hash    CHAR(64)     NOT NULL,
  generated_by    CHAR(32)     NOT NULL,
  generated_at    DATETIME(3)  NOT NULL,
  created_at      DATETIME(3)  NOT NULL,
  updated_at      DATETIME(3)  NOT NULL,
  PRIMARY KEY (id),
  KEY idx_report_run (workspace_id, run_id, report_type, report_version),
  KEY idx_report_comparison (workspace_id, comparison_id),
  CONSTRAINT ck_eval_report_summary CHECK (JSON_VALID(summary)),
  CONSTRAINT ck_eval_report_content CHECK (JSON_VALID(report_content))
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
```

报告按 `(workspace_id, run_id, report_type, report_version)` 只追加；`content_hash` 为
规范化 `report_content` 的 SHA-256。`report_content` 保存指标统计、执行统计、数据质量、
逐题索引和对比配对，不复制完整原始 Case；完整答案/证据读取时从 `eval_case_result`
关联。`comparison_id` 非空时 `report_type=comparison`。

### 8.5 `eval_run_comparison`（P3.3）

```sql
CREATE TABLE eval_run_comparison (
  id                CHAR(32)     NOT NULL,
  workspace_id      CHAR(32)     NOT NULL,
  comparison_name   VARCHAR(255) NOT NULL,
  baseline_run_id   CHAR(32)     NOT NULL,
  candidate_run_id  CHAR(32)     NOT NULL,
  status            VARCHAR(16)  NOT NULL DEFAULT 'ready',
  compatibility     LONGTEXT     NOT NULL,
  summary           LONGTEXT     NOT NULL,
  report_id         CHAR(32)     NULL,
  created_by        CHAR(32)     NOT NULL,
  created_at        DATETIME(3)  NOT NULL,
  updated_at        DATETIME(3)  NOT NULL,
  PRIMARY KEY (id),
  KEY idx_comparison_workspace (workspace_id, created_at),
  KEY idx_comparison_baseline (baseline_run_id),
  KEY idx_comparison_candidate (candidate_run_id),
  KEY idx_comparison_report (report_id),
  CONSTRAINT ck_eval_run_comparison_compatibility CHECK (JSON_VALID(compatibility)),
  CONSTRAINT ck_eval_run_comparison_summary CHECK (JSON_VALID(summary))
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
```

`compatibility` 固化数据集/版本、Case 覆盖、指标集合、规则版本、Judge 模型差异和
warnings；`summary` 保存对比结论。`baseline_run_id`、`candidate_run_id` 的逻辑约束在
应用层校验，要求同一 `dataset_id` 与 `version_id`。

---

## 9. 迁移元数据

### 9.1 `schema_migration`

```sql
CREATE TABLE schema_migration (
  version     VARCHAR(32)  NOT NULL,
  name        VARCHAR(255) NOT NULL,
  checksum    CHAR(64)     NOT NULL,
  applied_at  DATETIME(3)  NOT NULL,
  execution_ms INT         NOT NULL DEFAULT 0,
  PRIMARY KEY (version)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
```

规则：

- 迁移文件按版本号顺序执行；已执行文件的 checksum 不得变化。
- 使用 `GET_LOCK('rag_eval_migrate', 30)` 防止并发迁移。
- MySQL DDL 自动提交，失败时记录已执行步骤，修复后从断点继续；不假装事务回滚。
- 每个迁移提供 `-- dry-run`（仅打印 SQL）与 `-- verify`（执行后校验）。

### 9.2 `eval_legacy_map`

用于迁移追溯（可选，但推荐）：

```sql
CREATE TABLE eval_legacy_map (
  id            CHAR(32)     NOT NULL,
  entity_type   VARCHAR(32)  NOT NULL, -- dataset|version|run|case|metric|credential
  legacy_id     VARCHAR(64)  NOT NULL,
  new_id        CHAR(32)     NOT NULL,
  legacy_tenant CHAR(32)     NULL,
  migrated_at   DATETIME(3)  NOT NULL,
  checksum      CHAR(64)     NULL,
  PRIMARY KEY (id),
  UNIQUE KEY uk_legacy (entity_type, legacy_id),
  KEY idx_legacy_new (entity_type, new_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
```

### 9.3 `migration_checkpoint`（迁移期临时表）

```sql
CREATE TABLE migration_checkpoint (
  step        VARCHAR(64) NOT NULL,
  status      VARCHAR(16) NOT NULL,   -- pending|running|done|failed
  started_at  DATETIME(3) NULL,
  finished_at DATETIME(3) NULL,
  rows_in     BIGINT NULL,
  rows_out    BIGINT NULL,
  error       LONGTEXT NULL,
  PRIMARY KEY (step)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
```

切换完成后可保留用于审计，也可在确认不再回滚后删除。

---

## 10. 关键查询与索引验证

| 查询 | 使用索引 |
|---|---|
| 某 workspace 最近 Run | `idx_run_workspace(workspace_id, created_at)` |
| 某 Target 的运行中 Run | `idx_run_target(target_id, status)` |
| Run 的 case 列表 | `uk_case(run_id, case_id)` |
| Run 的指标聚合 | `idx_metric_run(run_id, metric_name)` |
| 数据集版本列表 | `uk_version_no(dataset_id, version_no)` |
| 样本分页 | `uk_sample_seq(version_id, seq)` |
| 金标 chunk 校验 | `uk_sample_id(version_id, sample_id)` + API |
| 审计检索 | `idx_audit_ws(workspace_id, created_at)` |

**切勿**在 `eval_case_result.question/actual_output` 上建全文索引；报告不做全文检索，避免大字段索引膨胀。

---

## 11. 容量与保留

| 表 | 当前 | 估算（10 万 case） | 说明 |
|---|---:|---:|---|
| `eval_run` | 54 | 1 万 | 每 Run 约 1KB |
| `eval_case_result` | 402 | 10 万 | 每行 2–20KB（含上下文） |
| `eval_metric_result` | 1359 | 160 万 | 每行约 0.5–2KB |
| `eval_dataset_sample` | 206 | 100 万 | 每行 1–10KB |
| 磁盘 | <100MB | 20–60GB | 取决于上下文长度 |

保留：

- Run/Case/Metric：默认永久保留，可按 workspace 配置归档。
- 审计：180 天。
- 幂等缓存：1 小时（Redis，不入库）。
- 对象存储：数据集版本删除时软删除 7 天后再物理删除。

---

## 12. 备份与恢复

1. 每日全量：`mysqldump --single-transaction --routines --triggers`。
2. 每小时 binlog 备份；`binlog_expire_logs_seconds` ≥ 7 天。
3. 对象存储：版本化 + 跨桶复制（可选）。
4. 恢复演练：每季度在隔离库恢复一次，跑迁移校验与报告打开测试。
5. 迁移前额外快照：`rag_eval_pre_migration_YYYYMMDD`。

---

## 13. 与旧表的字段映射（摘要）

| 旧表/字段 | 新表/字段 | 处理 |
|---|---|---|
| `eval_dataset.tenant_id` | `eval_dataset.workspace_id` + `legacy_tenant_id` | 单 workspace 映射 |
| `eval_dataset.status=0` | `deleted_at` | 用旧 `update_time` 转 UTC |
| `eval_dataset_version.storage_path` | `storage_key` | 复制对象后重写 |
| `eval_run.backend` | `adapter_name` | `go→legacy_go_chat`；`python→legacy_python_history` |
| `eval_run.judge_model` | `judge_model_snapshot` + `legacy_judge_ref` | 无法还原密钥，标记 unresolved |
| `eval_run.backend` | `rerunnable` | `python` 历史 Run 置 0；legacy 目标禁跑 |
| `eval_case_result` | 同名字段 + `target_id` | `target_id=legacy` |
| `eval_metric_result` | 同名字段 + `rule_version/context_source` | 按指标注册表补；未知写 `legacy-unknown` |
| `eval_worker_credential.token_hash` | 同名 | 原样复制，标记 legacy |
| `create_time/create_date` | `created_at/updated_at` | epoch/日期 → UTC DATETIME(3) |

完整迁移步骤见 `docs/migration-plan.md`。
