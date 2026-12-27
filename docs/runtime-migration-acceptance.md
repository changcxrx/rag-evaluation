# 运行环境迁移验收报告

- 验收日期：2026-12-04
- WSL 发行版：`openEuler-20.03`
- 正式项目目录：`/root/code/rag-evaluation-platform`
- Compose 项目：`rag-eval-p1`
- 验收性质：已执行正式切换；未删除网络、未删除数据卷、未执行数据库迁移或 seed

## 1. 结论

| 验收项 | 结果 |
| --- | --- |
| eval-init 幂等性 | 通过；只执行 Bucket head/create，两次执行均 exit 0，Bucket 未重建 |
| 新目录镜像构建 | 通过；`build_exit=0`，Build Context 为 `/root/code/rag-evaluation-platform` |
| 容器重建 | 通过；7 个 Compose 容器全部重建，6 个长期服务运行，`eval-init` Exited (0) |
| 路径标签 | 通过；所有容器的 config_files/working_dir 指向 `/root/code`，无 `/mnt/e` 或 `cmcc_ragflow` |
| 网络 | 通过；`rag-eval-p1-net` ID 未改变 |
| 三个数据卷 | 通过；名称、Mountpoint、CreatedAt、Labels 全部保持 |
| S3 对象 | 通过；切换前后均为 0 个对象，manifest SHA-256 一致 |
| 数据库 | 通过；19 张表、19 条迁移记录、pending=0、默认 Workspace ID 未变 |
| API/Web/Nginx/Worker | 通过；健康检查正常，Worker 每 10 秒心跳 |
| Git | HEAD 仍为 `816251c`；未创建新提交；报告和 README 为未提交文档变更 |

**运行栈已从 `/mnt/e` 来源切换到 `/root/code`，未发现功能性遗留问题。** 仍有两个元数据残留，见第 15 节。

## 2. 切换前 Git 状态

```text
HEAD: 816251cdda412be993410fff9559f98b3d753204
HEAD short: 816251c
working tree: clean
log:
816251c docs: add runtime migration preflight
cf315a3 P1.2: MySQL schema and migration framework
e4adb57 P1.1: independent evaluation platform skeleton
```

P1.1 `e4adb57`、P1.2 `cf315a3` 和预检提交 `816251c` 均保留。

## 3. eval-init 幂等性代码审查

### 3.1 执行路径

- Compose 定义：`eval-init` 使用 `rag-eval-p1-api:local`，命令为 `python /app/scripts/init_bucket.py`，`restart: "no"`。
- 运行容器：`entrypoint=null`，`cmd=["python","/app/scripts/init_bucket.py"]`，用户为 `eval`。
- `scripts/init_bucket.py` 调用 `get_settings()`、`build_s3_client()`、`ensure_bucket()`；没有其他初始化入口。
- `build_s3_client()` 只创建 boto3 client，没有 Bucket 或对象写操作。
- Dockerfile 的默认 CMD 被 Compose command 覆盖，不会启动 API 进程。

### 3.2 实际 S3 操作

`ensure_bucket()` 的逻辑：

1. `head_bucket(Bucket=...)` 检查 Bucket；
2. Bucket 存在时直接返回 `False`，不删除、不清空、不覆盖；
3. 只有错误码属于 `404`、`NoSuchBucket`、`NotFound` 时，才执行 `create_bucket`；
4. 失败时最多重试 15 次，每次间隔 2 秒；
5. 没有 `delete_object`、`delete_bucket`、`put_object`、`upload_file`、`upload_fileobj`、`delete_objects`、`clear_bucket` 等路径。

结论：**脚本只做安全的 Bucket 检查和创建，不会删除已有对象、不会清空对象存储、不会覆盖已有业务对象。**

## 4. 两次 eval-init 执行结果

使用新项目目录、同一 Compose 项目配置，连续执行两次：

```text
docker compose -p rag-eval-p1 -f docker/docker-compose.yml run --rm --no-deps -T eval-init
```

| 执行 | 时间（UTC） | exit | bucket_created | 日志 |
| --- | --- | --- | --- | --- |
| 第 1 次 | `2026-12-04T07:01:57.950Z` | 0 | false | `bucket_ready`, attempt 1 |
| 第 2 次 | `2026-12-04T07:01:59.830Z` | 0 | false | `bucket_ready`, attempt 1 |

两次都确认 Bucket 已存在并直接返回，没有重建 Bucket。切换过程中 `eval-init` 再次执行：

```text
2026-12-04T07:06:58.421Z bucket_ready bucket_created=false attempt=1
```

## 5. Bucket 对象清单对比

Bucket：`rag-eval-datasets`

| 时间点 | 对象数 | 总大小 | manifest SHA-256 |
| --- | --- | --- | --- |
| 切换前 | 0 | 0 | `e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855` |
| 两次 eval-init 后 | 0 | 0 | `e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855` |
| 正式切换后 | 0 | 0 | `e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855` |

对象 Key/Size/ETag 清单为空；没有对象被删除、覆盖或修改。

## 6. Compose 配置检查

`docker compose config --quiet` 返回 `CONFIG_OK`。

| 项目 | 结果 |
| --- | --- |
| 项目名 | `rag-eval-p1` |
| 默认服务 | `mysql`、`redis`、`minio`、`eval-init`、`eval-api`、`eval-worker`、`eval-web` |
| 可选服务 | `eval-test`（test profile，未启动） |
| 镜像 | API/Worker/Web 为本地新镜像；MySQL/Redis/Silo 版本未变 |
| 端口 | 9385、8080、3307、6380、9002、9003，均与切换前一致 |
| 网络 | `default` -> `rag-eval-p1-net` |
| 卷 | `mysql_data`、`redis_data`、`minio_data` 分别解析为三个现有 `rag-eval-p1_*` 卷 |
| Build Context | 全部为 `/root/code/rag-evaluation-platform` |
| `/mnt/e` 引用 | 未发现 |
| `cmcc_ragflow` 引用 | 未发现 |
| Healthcheck / Restart Policy | 与切换前一致 |

## 7. 镜像构建结果

```text
docker compose -p rag-eval-p1 -f docker/docker-compose.yml build
build_exit=0
```

| 镜像 | 新 Image ID |
| --- | --- |
| `rag-eval-p1-api:local` | `sha256:bff38563bccc307059e4b7756e23e5abc173f7498766c5f6a8fb476eaf984c9d` |
| `rag-eval-p1-worker:local` | `sha256:30c3416099e7cfd399752d012c0b5325c53c9bdb9b23d07d140cbba4531453ba` |
| `rag-eval-p1-web:local` | `sha256:d62837e9f807b02c7713416e5220c9175df38acbdc8b1235b05d6ecf279b2982` |

API 镜像内已确认包含：

```text
/app/scripts/init_bucket.py
/app/scripts/migrate.py
/app/migrations/0000_schema_migration.sql
```

构建上下文来自 `/root/code`；构建期间现有容器保持运行，未修改数据卷和网络。

## 8. 容器重建结果

执行：

```text
docker compose -p rag-eval-p1 -f docker/docker-compose.yml up -d --force-recreate --no-build
switch_exit=0
```

| 容器 | 旧 ID（前缀） | 新 ID（前缀） | 状态 |
| --- | --- | --- | --- |
| `rag-eval-p1-eval-api-1` | `363d063ac765` | `635e01de8b45` | Up (healthy) |
| `rag-eval-p1-eval-init-1` | `e3307defa0f6` | `70a5e4c0142f` | Exited (0) |
| `rag-eval-p1-eval-web-1` | `b119ea730281` | `a61d5b6e2a14` | Up |
| `rag-eval-p1-eval-worker-1` | `0feb4da3c752` | `ebf3739fd63e` | Up |
| `rag-eval-p1-minio-1` | `a8a8aae82c41` | `4b608185ff89` | Up (healthy) |
| `rag-eval-p1-redis-1` | `5218b0337172` | `3172a2b909de` | Up (healthy) |
| `rag-eval-p1-mysql-1` | `e9cffe495dcd` | `fe0e524ae643` | Up (healthy) |

6 个长期运行服务正常；`eval-init` 正常退出。未删除网络或数据卷。

## 9. 切换前后容器标签

| 标签 | 切换前 | 切换后 |
| --- | --- | --- |
| `com.docker.compose.project` | `rag-eval-p1` | `rag-eval-p1` |
| `com.docker.compose.project.config_files` | `/mnt/e/.../docker/docker-compose.yml` | `/root/code/rag-evaluation-platform/docker/docker-compose.yml` |
| `com.docker.compose.project.working_dir` | `/mnt/e/.../docker` | `/root/code/rag-evaluation-platform/docker` |
| `com.docker.compose.project.environment_file` | `/mnt/e/...` 根目录环境文件 | `null`（Compose 自动加载模式未生成该标签） |
| `/mnt/e` 路径 | 存在 | 不存在 |
| `cmcc_ragflow` 路径 | 不存在 | 不存在 |

结论：所有容器的 Compose 文件标签和工作目录标签已指向 `/root/code`；没有容器继续引用 `/mnt/e`。`environment_file` 标签在切换后为空，不是旧路径，见第 15 节。

## 10. 网络对比

| 字段 | 切换前 | 切换后 | 结果 |
| --- | --- | --- | --- |
| Name | `rag-eval-p1-net` | `rag-eval-p1-net` | 一致 |
| Network ID | `359811e4273dd2f613967576c3d247f26af9e3998524af31b9d8906d8384ec3e` | 同左 | 一致 |
| Driver | `bridge` | `bridge` | 一致 |
| Subnet | `172.30.0.0/16` | `172.30.0.0/16` | 一致 |
| Project 标签 | `rag-eval-p1` | `rag-eval-p1` | 一致 |

容器重建后 IP 可能变化，但网络 ID 未改变，服务名 DNS 继续可用。

## 11. 三个数据卷对比

| 卷 | 切换前 | 切换后 | 结果 |
| --- | --- | --- | --- |
| `rag-eval-p1_mysql_data` | Name/Mountpoint/CreatedAt/Labels 已记录 | 完全相同 | 保留 |
| `rag-eval-p1_redis_data` | Name/Mountpoint/CreatedAt/Labels 已记录 | 完全相同 | 保留 |
| `rag-eval-p1_minio_data` | Name/Mountpoint/CreatedAt/Labels 已记录 | 完全相同 | 保留 |

三个卷的 Mountpoint 仍为：

```text
/var/lib/docker/volumes/rag-eval-p1_mysql_data/_data
/var/lib/docker/volumes/rag-eval-p1_redis_data/_data
/var/lib/docker/volumes/rag-eval-p1_minio_data/_data
```

容器实际挂载仍为：

```text
mysql  -> rag-eval-p1_mysql_data:/var/lib/mysql
redis  -> rag-eval-p1_redis_data:/data
minio  -> rag-eval-p1_minio_data:/data
```

未创建匿名卷或同名新卷。

## 12. 数据库完整性对比

切换前后均使用只读命令：

```text
python /app/scripts/migrate.py --status
python /app/scripts/migrate.py --verify
```

| 项目 | 切换前 | 切换后 |
| --- | --- | --- |
| Database | `rag_eval` | `rag_eval` |
| 表数量 | 19 | 19 |
| 迁移记录 | 19 | 19 |
| pending | 0 | 0 |
| 迁移校验 | 19 个 `ok` | 19 个 `ok` |
| 默认 Workspace ID | `813d2de3353c55d1901f563196a7401d` | 同左 |
| 连接测试 | `1` | `1` |

未执行迁移、seed 或业务写操作。`--verify` 仅在会话内创建临时表用于结构比较，不改变持久化结构。

## 13. 服务健康检查

### API

```text
GET http://127.0.0.1:9385/healthz
{"status":"ok","dependencies":{"mysql":"ok","redis":"ok","s3":"ok"}}
```

### Web

```text
GET http://127.0.0.1:8080/
HTTP 200
```

### Nginx

```text
GET http://127.0.0.1:8080/api/healthz
HTTP 200
```

### Worker

```text
worker_started heartbeat_seconds=10
worker_heartbeat 2026-12-04T07:07:08Z
worker_heartbeat 2026-12-04T07:07:18Z
worker_heartbeat 2026-12-04T07:07:28Z
worker_heartbeat 2026-12-04T07:07:38Z
```

Worker 持续运行，无异常退出，心跳间隔 10 秒。

### 基础设施

- MySQL：healthy
- Redis：healthy
- Silo：healthy
- eval-init：Exited (0)

## 14. Git 最终状态

Git 检查在生成报告前执行：

```text
HEAD: 816251cdda412be993410fff9559f98b3d753204
HEAD short: 816251c
working tree: clean
```

按任务要求未创建新提交、未推送远端。报告 `docs/runtime-migration-acceptance.md` 和 README 链接是本次新增的未提交文档变更。

## 15. 是否完全脱离 /mnt/e 与遗留问题

### 已脱离

- 新镜像 Build Context：`/root/code/rag-evaluation-platform`
- 所有容器 config_files：`/root/code/rag-evaluation-platform/docker/docker-compose.yml`
- 所有容器 working_dir：`/root/code/rag-evaluation-platform/docker`
- 容器标签中没有 `/mnt/e` 或 `cmcc_ragflow`
- 运行中的 Compose 项目配置来源：`/root/code`

### 遗留问题

1. **`environment_file` 标签为空**：切换使用项目根目录自动加载环境文件，Compose 2.27.1 没有生成该标签的值。值不是旧路径，不影响运行；若要求标签完整，可在人工确认后再次执行带显式环境文件参数的 Compose 命令。
2. **`config-hash` 标签仍显示旧值**：路径类标签和运行容器均已更新，但该元数据标签未刷新；不影响当前运行、网络、卷或数据。若后续 Compose 因此判断需要重建，可按维护窗口再次重建。
3. **旧 `/mnt/e` 项目副本仍存在**：未删除，当前运行栈不再引用；是否清理由人工决定。
4. **文档尚未提交**：按任务要求“不创建新提交”，报告和 README 变更保留在工作区，HEAD 仍为 `816251c`。

## 16. 停止条件核对

| 条件 | 结果 |
| --- | --- |
| eval-init 幂等性通过 | 是 |
| 新项目镜像构建成功 | 是 |
| 六个长期运行服务正常 | 是 |
| eval-init 正常退出 | 是，Exited (0) |
| 全部容器路径标签指向 `/root/code` | 是；`environment_file` 为空，见第 15 节 |
| 原有网络 ID 未改变 | 是 |
| 原有三个数据卷完整保留 | 是 |
| Bucket 对象没有变化 | 是，前后均为空 |
| API、Web、Worker 正常 | 是 |
| 数据库 19 张表、19 条迁移记录完整 | 是 |
| Git HEAD 和工作区符合要求 | HEAD 仍为 `816251c`；报告/README 为未提交文档变更 |

未执行 P1.2 补充验收，未开始 P1.3。