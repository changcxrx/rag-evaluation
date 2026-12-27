# 数据库迁移

本目录是独立评测平台唯一的 MySQL Schema 来源。当前包含 21 个迁移文件：

- `0000_schema_migration.sql`：迁移元数据表
- `0001`–`0018`：18 张业务/元数据表
- `0019`–`0020`：版本化报告表 `eval_report`、对比表 `eval_run_comparison`
- 不创建 `eval_legacy_map`、`migration_checkpoint`（P1.2 边界）

## 1. 约定

1. 文件名固定为 `NNNN_lower_snake_name.sql`，按版本号升序执行。
2. 一个文件只包含一条 `CREATE TABLE` 语句；当前不支持在同一文件中混入多条 DDL。
3. 已执行文件不可修改。执行器保存文件字节的 SHA-256；校验和不一致立即失败。
4. MySQL DDL 自动提交。执行器**不声称**事务回滚；中断后按“已建表 + 未登记”恢复。
5. 不使用数据库外键；`workspace_id/target_id/run_id/...` 均为逻辑关联。
6. 时间字段统一 `DATETIME(3)`，由应用写入 UTC；迁移连接会执行 `SET time_zone = '+00:00'`。
7. 字符集/排序规则统一 `utf8mb4` / `utf8mb4_0900_ai_ci`，引擎 InnoDB。
8. 所有 `CHECK` 约束显式命名，便于结构校验和后续变更。

## 2. 执行器行为

`scripts/migrate.py`：

| 模式 | 行为 | 是否写库 |
|---|---|---|
| 默认 | 获取 `GET_LOCK('rag_eval_migrate', 30)`，校验所有已登记迁移的 checksum，按版本执行 pending 文件并登记 | 是 |
| `--dry-run` / `--check` | 校验 checksum，打印 pending SQL | 否（不获取迁移锁、不建表） |
| `--status` | 打印 applied/pending 状态 | 否 |
| `--verify` | 校验已登记迁移对应的真实表结构；存在 pending 时失败 | 否（仅创建会话级临时表） |

执行完成后释放锁。锁获取超时返回非 0，不继续执行。

### 中断恢复

每个迁移文件执行前：

1. 如果 `schema_migration` 中没有该版本，但目标表已存在：
2. 用迁移 SQL 创建同名会话级 `CREATE TEMPORARY TABLE`；
3. 比较临时表与真实表的 `SHOW CREATE TABLE`（列、类型、默认值、索引、生成列、CHECK）；
4. 完全一致 → 只补登记 `schema_migration`，不重复执行 DDL；
5. 不一致 → 失败并输出差异，不登记，等待人工修复。

比较时会忽略 `AUTO_INCREMENT=<n>` 和 CHECK 约束的返回顺序，但不忽略列顺序、索引列顺序或约束内容。

## 3. 常用命令

在 `rag-evaluation-platform/` 目录执行。`make` 目标会通过一次性容器执行，不重启 `eval-api`：

```bash
make migrate                 # 应用 pending
make seed                    # 创建 default workspace（幂等）
make test-db                 # 创建独立 rag_eval_test 并授权
make test                    # 在 compose 网络内跑全部测试
```

直接调用脚本：

```bash
docker compose -f docker/docker-compose.yml run --rm --no-deps \
  -v "$PWD/scripts:/app/scripts:ro" \
  -v "$PWD/migrations:/app/migrations:ro" \
  eval-api python scripts/migrate.py --dry-run

docker compose -f docker/docker-compose.yml run --rm --no-deps \
  -v "$PWD/scripts:/app/scripts:ro" \
  -v "$PWD/migrations:/app/migrations:ro" \
  eval-api python scripts/migrate.py --verify
```

测试库必须显式指定，不能指向 `rag_eval`：

```bash
docker compose -f docker/docker-compose.yml run --rm --no-deps \
  -e EVAL_MYSQL_DATABASE=rag_eval_test \
  -v "$PWD/scripts:/app/scripts:ro" \
  -v "$PWD/migrations:/app/migrations:ro" \
  eval-api python scripts/migrate.py
```

生产镜像已通过 `docker/Dockerfile.api` 复制 `migrations/`，正常构建后可省略 bind mount。

## 4. 默认 Workspace

`scripts/seed.py` 只创建：

- `slug=default`
- `name=Default Workspace`
- `status=1`
- 确定性 UUID v5 由 `scripts/seed.py` 生成，示例值为 `813d2de3353c55d1901f563196a7401d`

不创建用户、密码、API Key 或 Worker Token。重复执行只读取已有行，不修改其状态。

## 5. JSON 字段约束

对明确的 JSON 字段使用显式命名约束：

```sql
CONSTRAINT ck_<table>_<field>
  CHECK (<field> IS NULL OR JSON_VALID(<field>))
```

约束矩阵与“未约束字段”的理由见 `docs/p1.2-schema-review.md`。历史迁移字段若包含非法 JSON，P5 必须显式失败/隔离，不能静默写入。

## 6. 测试与存储说明

- 迁移/Schema 测试使用独立数据库 `rag_eval_test`；测试入口会拒绝不以 `_test` 结尾的库名。
- S3 契约测试使用前缀 `p1.2-contract-tests/`，执行 put/get/list/delete 并校验 SHA-256。
- 当前实际 S3 兼容存储为 `pgsty/silo`，**不是官方 MinIO 镜像**；测试只依赖 S3 对象 API，不依赖 MinIO 专有接口。
- 测试失败不会被标记为 skipped；依赖不可用会直接失败。
