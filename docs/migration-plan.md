# 历史评测数据迁移方案

> 配套：`docs/database-design.md`、`docs/architecture.md`
> 状态：P0 设计稿，待审核
> 原则：旧库不删、不改、可回滚；迁移可重入；历史结论不补造

---

## 1. 迁移目标与原则

### 1.1 目标

1. 将 `cmcc_ragflow` 的 `rag_flow` 库中全部评测数据迁入独立库 `rag_eval`。
2. 保留数据集版本、Run、Case、Metric、Worker 凭据的完整历史。
3. 历史 Run 可在新平台打开报告，数值、状态、样本与旧系统一致。
4. 迁移过程不产生重复 Run、不丢失样本、不改变指标语义。
5. 迁移失败可回滚，旧系统继续可用。

### 1.2 原则

| 原则 | 含义 |
|---|---|
| 只读源库 | ETL 使用只读账号，不修改 `rag_flow` |
| 原 ID 保留 | 主键原样搬运；新增 `legacy_*` 字段用于追溯 |
| 显式未知 | 历史缺失的版本/配置标记 `unavailable`，不推测 |
| 可重入 | 每条记录有 `legacy_map` 唯一键，重复执行不重复插入 |
| 先备份 | 迁移前备份源库、目标库、对象存储清单 |
| 并行验证 | 切换前新旧系统并行只读对比 |
| 不删旧数据 | 切换后旧库只读保留至少 30 天 |

---

## 2. 迁移范围与基线

### 2.1 数据量（2026-12-04 实测）

| 表 | 行数 | 说明 |
|---|---:|---|
| `eval_dataset` | 8 | 全部 `status=1`，无软删除 |
| `eval_dataset_version` | 11 | `file_hash` 无空值 |
| `eval_dataset_sample` | 206 | `(version_id, sample_id)` 无重复 |
| `eval_dataset_import_log` | 15 | — |
| `eval_run` | 54 | 全部终态；`case_ids`/`dispatch` 均非空 |
| `eval_run_batch` | 123 | — |
| `eval_case_result` | 402 | 无孤儿 |
| `eval_metric_result` | 1359 | completed 1120 / not_applicable 92 / scoring_failed 147 |
| `eval_worker_credential` | 1 | SHA-256 哈希 |
| 对象存储 | 11 个版本文件 | 需复制并校验 `file_hash` |

### 2.2 Run 状态矩阵（迁移后必须完全一致）

| backend | completed | partial | failed | canceled | 合计 |
|---|---:|---:|---:|---:|---:|
| go | 10 | 4 | 7 | 9 | 30 |
| python | 7 | 6 | 5 | 6 | 24 |
| 合计 | 17 | 10 | 12 | 15 | 54 |

补充：`judge_model` 为空 1 条；全部 Run 终态，无“迁移中又产生新结果”的并发问题。

### 2.3 迁移窗口

数据量很小（<100MB），建议**离线窗口 30–60 分钟**：

1. 停止创建新评测 Run（可继续正常聊天业务）。
2. 等待 Worker 清空队列（`XLEN eval:queue == 0` 且无 pending）。
3. 执行 ETL。
4. 校验。
5. 切换网关。
6. 恢复新 Run 创建。

不建议首版做在线双写；复杂度高、收益低。

---

## 3. 目标模型映射

### 3.1 Workspace

当前仅 1 个租户。创建：

```
workspace_id = ws_default
name         = "默认工作区"
slug         = "default"
```

各表保留 `legacy_tenant_id`，便于未来多租户拆分时回溯。

### 3.2 Legacy Target

新建一个不可执行的“历史目标”，用于承载历史 Run：

```
target_id   = tgt_legacy_cmcc
name        = "cmcc-ragflow（历史导入）"
base_url    = https://<当前地址>   # 仅展示
enabled     = 0                    # 历史目标不参与新评测
adapter_name= legacy_python_history / legacy_go_chat（按 Run 分别记录）
contract_version = "legacy"
```

- **不要**把历史 Run 重新指向当前生产 Target；否则未来该 Target 配置变化会污染历史解释。
- 历史目标禁用，不提供“新建 Run”入口。

### 3.3 历史 Run 的 adapter 映射

| 旧 `backend` | 新 `adapter_name` | 可重跑 |
|---|---|---|
| `go` | `legacy_go_chat` | 否（历史目标禁用；如需重跑，新建 Run 选新 Target） |
| `python` | `legacy_python_history` | 否（新平台无 Python 运行时） |

> 新增 `eval_run.rerunnable` 字段（默认 1），历史 python Run 与 legacy 目标 Run 置 0；前端隐藏“重跑”。

### 3.4 Snapshot 策略（关键）

历史 Run 在创建时没有保存目标版本/助手配置。迁移时：

- 为每个 Run 创建 `eval_target_snapshot`；
- `snapshot_origin = 'legacy_import'`；
- `snapshot_status = 'partial'`；
- `target_id = tgt_legacy_cmcc`；
- `chat_id` 保留；
- `product_version/build_version/git_commit/api_contract_version/prompt/model/retrieval/kbs` 全部 `NULL`；
- `unavailable_fields` 明确列出：
  ```json
  ["target.product_version","target.build_version","target.git_commit",
   "chat.prompt","chat.model","chat.retrieval","kbs[].index_version"]
  ```
- `captured_at` = 迁移时间，仅表示“导入时间”，不代表 Run 创建时间。

**禁止**：在迁移时读取当前助手配置，伪装成历史快照。若 UI 需要参考，单独显示“当前配置（非历史）”，并标注时间。

---

## 4. 迁移架构与工具

### 4.1 组件

```
scripts/migrate_legacy.py
  ├── source: MySQL 只读连接（rag_flow）
  ├── target: MySQL 读写连接（rag_eval）
  ├── object: S3 源/目标客户端
  ├── modes: --dry-run | --execute | --verify | --resume
  └── checkpoints: eval_legacy_map + migration_checkpoint
```

建议新增：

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
);
```

### 4.2 执行顺序（外键逻辑顺序）

1. workspace / admin user
2. `eval_target`（legacy）+ 凭据（无）
3. `eval_dataset` → `eval_dataset_version` → `eval_dataset_sample` → `eval_dataset_import_log`
4. `eval_run` → `eval_target_snapshot` → `eval_run_batch`
5. `eval_case_result` → `eval_metric_result`
6. `eval_worker_credential`
7. 对象存储复制
8. 校验

### 4.3 幂等与断点

- 每张表先查 `eval_legacy_map(entity_type, legacy_id)`；存在则跳过或更新非关键字段。
- `eval_run.legacy_run_id` 唯一索引兜底。
- 批量提交：每 500 行一个事务。
- `migration_checkpoint` 记录每步行数与错误；`--resume` 从最后失败步骤继续。
- 失败不删除已写入行；修复后重跑。

---

## 5. 分步执行

### M0：准备与冻结（T-1 天 ～ T0）

1. 通知：暂停创建评测 Run；正常聊天不受影响。
2. 备份源库：
   ```bash
   mysqldump --single-transaction --routines --triggers \
     --databases rag_flow > /backup/rag_flow_$(date +%F).sql
   ```
3. 记录基线：
   ```sql
   SELECT 'eval_dataset', COUNT(*) FROM rag_flow.eval_dataset
   UNION ALL SELECT 'eval_dataset_version', COUNT(*) FROM rag_flow.eval_dataset_version
   UNION ALL SELECT 'eval_dataset_sample', COUNT(*) FROM rag_flow.eval_dataset_sample
   UNION ALL SELECT 'eval_run', COUNT(*) FROM rag_flow.eval_run
   UNION ALL SELECT 'eval_run_batch', COUNT(*) FROM rag_flow.eval_run_batch
   UNION ALL SELECT 'eval_case_result', COUNT(*) FROM rag_flow.eval_case_result
   UNION ALL SELECT 'eval_metric_result', COUNT(*) FROM rag_flow.eval_metric_result;
   ```
4. 创建目标库、账号、迁移：
   ```sql
   CREATE DATABASE rag_eval CHARACTER SET utf8mb4 COLLATE utf8mb4_0900_ai_ci;
   CREATE USER 'rag_eval'@'%' IDENTIFIED BY '<secret>';
   GRANT SELECT, INSERT, UPDATE, DELETE, CREATE, ALTER, INDEX ON rag_eval.* TO 'rag_eval'@'%';
   ```
5. 执行目标库迁移：`python scripts/migrate.py --database rag_eval`。
6. 创建 workspace 与管理员。

### M1：数据集与对象

1. 复制 `eval_dataset` 8 行。
2. 复制 `eval_dataset_version` 11 行。
3. 复制 `eval_dataset_sample` 206 行。
4. 复制 `eval_dataset_import_log` 15 行。
5. 复制对象：
   - 源：`eval-dataset/<storage_path>`
   - 目标：`rag-eval-datasets/ws_default/datasets/<dataset_id>/v<version_no>/<file_name>`
   - 校验：目标对象 SHA-256 == `eval_dataset_version.file_hash`。
6. 校验行数与 `file_hash`。

### M2：Run、Snapshot、Batch

1. 创建 `tgt_legacy_cmcc`。
2. 复制 `eval_run` 54 行：
   - `legacy_run_id = 原 id`
   - `adapter_name` 按 backend 映射
   - `rerunnable = 0`
   - `created_at/updated_at` 由 epoch 转换
   - `judge_model_snapshot` 写入 `{legacy_ref, display_name, unresolved: true}`
3. 为每个 Run 生成 partial snapshot。
4. 复制 `eval_run_batch` 123 行。

### M3：Case 与 Metric

1. 复制 `eval_case_result` 402 行：
   - `target_id = tgt_legacy_cmcc`
   - `target_request_id/http_status/trace_id = NULL`
   - `execution_hash` 原样保留
2. 复制 `eval_metric_result` 1359 行：
   - `rule_version`：按指标注册表补；未知写 `legacy-unknown`
   - `context_source`：按指标注册表补；未知写 `legacy-unknown`
   - `judge_model` 原样保留
3. 逐 Run 重算计数并与旧值比对；不一致则停止。

### M4：Worker 凭据

1. 复制 1 条 `eval_worker_credential`：
   - 保留 `token_hash`
   - `legacy_credential = 1`
   - `enabled = 1`（保证迁移后 Worker 可继续工作）
2. 记录轮换计划：30 天内签发新 Token 并停用旧 Token。

### M5：对象存储校验

对每个版本：

```
sha256(下载目标对象) == eval_dataset_version.file_hash
```

并对 10 个随机样本校验 `raw_json` 可解析、`content_hash` 一致。

### M6：并行验证

1. 新平台只读启动，打开全部 54 个 Run 的报告。
2. 对比旧系统报告：Case 数、指标数、均值、状态计数。
3. 随机抽取 20 个 Case，对比：
   - `actual_output`
   - `retrieval_context`
   - `evidence_knowledge`
   - `retrieval_rankings`
   - 每个 metric 的 `score/status/threshold/reason`
4. 运行校验脚本：`python scripts/migrate_legacy.py --verify`。

### M7：切换

1. 再次冻结旧系统写入。
2. 执行增量同步（若有新 Run；本次预计为 0）。
3. 校验通过后，将前端/网关的 `/api/v1/eval` 指向新平台。
4. 冒烟：
   - 登录
   - 打开历史 Run/报告
   - 创建新 Target 并测试连接
   - 用新 Target 跑 1 个 3-case Run
5. 旧系统进入只读模式，保留 30 天。

---

## 6. 字段映射明细

### 6.1 `eval_dataset`

| 旧 | 新 | 转换 |
|---|---|---|
| `id` | `id` | 原样 |
| `tenant_id` | `workspace_id` | `ws_default` |
| `tenant_id` | `legacy_tenant_id` | 原样 |
| `name/description` | 同名 | 原样 |
| `latest_version_no/version_count/sample_count` | 同名 | 原样 |
| `created_by` | `created_by` | 原样 |
| `status` | `status` | 原样 |
| `create_time` | `created_at` | `FROM_UNIXTIME` → UTC |
| `update_time` | `updated_at` | 同上 |
| `status=0` | `deleted_at` | 用 `update_time` 填充 |

### 6.2 `eval_dataset_version`

| 旧 | 新 | 转换 |
|---|---|---|
| `id/dataset_id/version_no` | 同名 | 原样 |
| `tenant_id` | `workspace_id` | `ws_default` |
| `file_name/file_format/file_hash/file_size` | 同名 | 原样 |
| `storage_bucket/storage_path` | `storage_bucket/storage_key` | 复制后写新 key |
| `total_rows/valid_rows/invalid_rows/warning_count` | 同名 | 原样 |
| `import_status/validation_summary/comment/created_by` | 同名 | 原样 |
| `create_time` | `created_at` | epoch → UTC |
| — | `dataset_hash` | 迁移时按样本计算 |

### 6.3 `eval_dataset_sample`

| 旧 | 新 | 转换 |
|---|---|---|
| `id/dataset_id/version_id/seq/sample_id` | 同名 | 原样 |
| `input/expected_output/context/additional_metadata/raw_json/warnings` | 同名 | 原样 |
| `tenant_id` | `workspace_id` | 从 dataset 带出 |
| — | `content_hash` | 规范化样本 JSON 的 SHA-256 |

### 6.4 `eval_run`

| 旧 | 新 | 转换 |
|---|---|---|
| `id` | `id` + `legacy_run_id` | 原样 |
| `tenant_id` | `workspace_id` + `legacy_tenant_id` | `ws_default` |
| — | `target_id` | `tgt_legacy_cmcc` |
| — | `target_snapshot_id` | 迁移生成 |
| `dataset_id/version_id/chat_id` | 同名 | 原样 |
| `backend` | `adapter_name` | `go→legacy_go_chat`；`python→legacy_python_history` |
| `judge_model` | `judge_model_snapshot` | `{legacy_ref, unresolved:true}`；`judge_model_id=NULL` |
| `metric_names` | 同名 | 原样 |
| — | `metric_rule_versions` | 按注册表生成 |
| `status/counters/case_ids/batch_size/totals/progress` | 同名 | 原样 |
| `started_at/finished_at/heartbeat_at/cancel_requested_at` | 同名 | epoch → UTC |
| `worker_id/dispatch/error/extra` | 同名 | 原样 |
| `created_by` | 同名 | 原样 |
| — | `rerunnable` | 历史 Run 置 0 |

### 6.5 `eval_case_result`

| 旧 | 新 | 转换 |
|---|---|---|
| `id/run_id/case_id` | 同名 | 原样 |
| `tenant_id` | `workspace_id` | `ws_default` |
| — | `target_id` | `tgt_legacy_cmcc` |
| `question/expected_output/actual_output` | 同名 | 原样 |
| `golden_context/retrieval_context/evidence_knowledge/evidence_chunks` | 同名 | 原样 |
| `execution_status/failure_kind/case_status/batch_no/attempt` | 同名 | 原样 |
| `execution_hash/latency_ms/error_message/extra` | 同名 | 原样 |
| `finished_at/create_time/update_time` | 同名/`created_at/updated_at` | epoch → UTC |
| — | `target_request_id/http_status/trace_id` | `NULL` |

### 6.6 `eval_metric_result`

| 旧 | 新 | 转换 |
|---|---|---|
| `id/run_id/case_result_id/metric_name/metric_group` | 同名 | 原样 |
| `score/threshold/passed/reason/status/attempt/judge_model` | 同名 | 原样 |
| `error_message/extra` | 同名 | 原样 |
| `tenant_id` | `workspace_id` | `ws_default` |
| — | `rule_version` | 注册表；未知 `legacy-unknown` |
| — | `context_source` | 注册表；未知 `legacy-unknown` |

### 6.7 `eval_worker_credential`

| 旧 | 新 | 转换 |
|---|---|---|
| `id/name/token_hash/enabled/note/last_seen_at/created_by` | 同名 | 原样 |
| `tenant_id` | `workspace_id` | `ws_default` |
| — | `legacy_credential` | 1 |

---

## 7. 校验方案

### 7.1 数量校验

```sql
-- 源
SELECT 'dataset', COUNT(*) FROM rag_flow.eval_dataset
UNION ALL SELECT 'version', COUNT(*) FROM rag_flow.eval_dataset_version
UNION ALL SELECT 'sample', COUNT(*) FROM rag_flow.eval_dataset_sample
UNION ALL SELECT 'run', COUNT(*) FROM rag_flow.eval_run
UNION ALL SELECT 'batch', COUNT(*) FROM rag_flow.eval_run_batch
UNION ALL SELECT 'case', COUNT(*) FROM rag_flow.eval_case_result
UNION ALL SELECT 'metric', COUNT(*) FROM rag_flow.eval_metric_result;

-- 目标
SELECT 'dataset', COUNT(*) FROM rag_eval.eval_dataset
UNION ALL SELECT 'version', COUNT(*) FROM rag_eval.eval_dataset_version
UNION ALL SELECT 'sample', COUNT(*) FROM rag_eval.eval_dataset_sample
UNION ALL SELECT 'run', COUNT(*) FROM rag_eval.eval_run
UNION ALL SELECT 'batch', COUNT(*) FROM rag_eval.eval_run_batch
UNION ALL SELECT 'case', COUNT(*) FROM rag_eval.eval_case_result
UNION ALL SELECT 'metric', COUNT(*) FROM rag_eval.eval_metric_result;
```

期望：`8 / 11 / 206 / 15 / 54 / 123 / 402 / 1359 / 1`（含 import_log、credential）。

### 7.2 状态矩阵校验

```sql
SELECT backend, status, COUNT(*)
FROM rag_flow.eval_run
GROUP BY backend, status
ORDER BY backend, status;
```

目标侧按 `adapter_name` 还原：

```sql
SELECT CASE adapter_name
         WHEN 'legacy_go_chat' THEN 'go'
         WHEN 'legacy_python_history' THEN 'python'
       END AS backend,
       status, COUNT(*)
FROM rag_eval.eval_run
GROUP BY backend, status;
```

必须与第 2.2 节完全一致。

### 7.3 校验和

对每张表按主键排序，计算规范化字段的 SHA-256：

```python
def table_digest(rows, fields):
    h = hashlib.sha256()
    for row in sorted(rows, key=lambda r: r["id"]):
        payload = json.dumps({f: row[f] for f in fields}, ensure_ascii=False,
                             sort_keys=True, default=str)
        h.update(payload.encode("utf-8"))
    return h.hexdigest()
```

对以下字段计算：

| 表 | 字段 |
|---|---|
| dataset | id,name,latest_version_no,sample_count |
| version | id,dataset_id,version_no,file_hash,total_rows |
| sample | id,version_id,sample_id,input,content_hash |
| run | id,dataset_id,version_id,status,counters |
| case | id,run_id,case_id,execution_status,execution_hash |
| metric | id,case_result_id,metric_name,score,status |

允许差异：仅时间字段（epoch→DATETIME 的秒级精度）与新增字段；其余必须一致。

### 7.4 聚合校验

```sql
-- 旧
SELECT run_id, COUNT(*), SUM(score), COUNT(score), COUNT(DISTINCT metric_name)
FROM rag_flow.eval_metric_result GROUP BY run_id;

-- 新
SELECT run_id, COUNT(*), SUM(score), COUNT(score), COUNT(DISTINCT metric_name)
FROM rag_eval.eval_metric_result GROUP BY run_id;
```

`SUM(score)` 允许 `1e-9` 浮点误差；行数、非空分数数、指标种数必须完全一致。

### 7.5 抽样校验

随机 20 个 Case，逐字段比较：

- `actual_output` 字符串完全相等；
- `retrieval_context` JSON 数组顺序与内容相等；
- `evidence_knowledge` 完全相等；
- `retrieval_rankings` JSON 规范化后相等；
- 每个 metric 的 `score/threshold/passed/status` 相等。

### 7.6 孤儿与约束校验

```sql
-- case 无 run
SELECT COUNT(*) FROM rag_eval.eval_case_result c
LEFT JOIN rag_eval.eval_run r ON r.id = c.run_id WHERE r.id IS NULL;

-- metric 无 case
SELECT COUNT(*) FROM rag_eval.eval_metric_result m
LEFT JOIN rag_eval.eval_case_result c ON c.id = m.case_result_id WHERE c.id IS NULL;

-- run 无 snapshot
SELECT COUNT(*) FROM rag_eval.eval_run r
LEFT JOIN rag_eval.eval_target_snapshot s ON s.run_id = r.id WHERE s.id IS NULL;
```

期望均为 0。

---

## 8. 回滚方案

### 8.1 切换前

- 旧库完整备份 + 旧对象存储清单。
- 新库 `rag_eval_pre_migration` 快照。
- ETL 脚本支持 `--verify`，未通过不切换。

### 8.2 切换后 30 天内

- 旧系统保持只读、数据不删。
- 回滚动作：
  1. 网关 `/api/v1/eval` 指回旧系统；
  2. 前端切回旧入口；
  3. 新平台停止创建 Run（避免产生无法回迁的数据）；
  4. 如需保留切换后新产生的 Run，导出为 JSON/CSV 存档，不强行反向写旧库。
- 明确边界：回滚恢复的是“历史数据与旧功能”，不是“新平台切换后新增的 Run”。这一点必须在切换公告中写明。

### 8.3 迁移失败

- 不删目标库；`migration_checkpoint` 标记失败步骤；
- 修复后 `--resume`；
- 若污染严重，`DROP DATABASE rag_eval` 后重建（仅限尚未切换、无新数据）。

---

## 9. 验收标准

- [ ] 9 张表行数与基线完全一致（8/11/206/15/54/123/402/1359/1）。
- [ ] Run 状态矩阵完全一致（17 completed / 10 partial / 12 failed / 15 canceled）。
- [ ] Metric 状态计数一致（1120 completed / 92 not_applicable / 147 scoring_failed）。
- [ ] 20 个抽样 Case 逐字段一致。
- [ ] 11 个数据集版本对象 SHA-256 与 `file_hash` 一致。
- [ ] 54 个历史 Run 均能打开报告，无 500。
- [ ] 无孤儿 case/metric/run。
- [ ] 历史 Run 的 Snapshot 标记 `partial`，缺失字段列明，未伪造。
- [ ] Worker 使用旧 Token 可继续消费（迁移后验证一次）。
- [ ] 回滚演练成功（网关切回旧系统，数据不丢）。

---

## 10. 风险与应对

| 风险 | 应对 |
|---|---|
| 迁移窗口内仍创建新 Run | 冻结入口 + 迁移后对比增量；`legacy_run_id` 唯一 |
| 时间字段时区错误 | 全部按 UTC 转换；抽样校验时间戳 |
| 大字段截断 | 使用 `MEDIUMTEXT/LONGTEXT`；迁移前后字节长度校验 |
| 旧 `extra` JSON 非法 | 原样保存，不解析；仅对已知字段做映射 |
| Judge 配置无法恢复 | 历史只读；新 Run 必须重新配置 Judge |
| Python Run 无法重跑 | 标记 `legacy_python_history` + `rerunnable=0`；UI 说明 |
| 对象存储复制中断 | 逐对象校验，断点续传；失败不影响数据库迁移 |
| 旧 Worker Token 泄露 | 30 天内轮换；审计旧 Token 使用 |
| 回滚后新数据丢失 | 切换公告明确；新平台只读演练期不产生新 Run |
