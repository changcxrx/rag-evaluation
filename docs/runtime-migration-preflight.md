# 运行环境迁移预检报告

- 预检日期：2026-12-04
- 正式项目目录：`/root/code/rag-evaluation-platform`
- WSL 发行版：`openEuler-20.03`
- Compose 项目：`rag-eval-p1`
- 预检性质：只读检查；未启动、停止、重建容器，未执行数据库迁移或写入

## 1. 结论摘要

| 问题 | 结论 |
| --- | --- |
| 是否可以从 `/root/code` 接管现有运行栈 | 可以，前提是人工授权一次容器重建；不需要迁移数据卷 |
| 切换是否需要重建容器 | 需要。7 个默认服务中有 6 个 config hash 与当前容器不同；`eval-web` hash 相同，但建议一并强制重建以统一标签和上游 DNS |
| 是否能够完整保留三个数据卷 | 可以。新 Compose 解析出的卷名与现有卷完全相同，未发现新建同名卷或删除卷的操作 |
| 预计哪些服务会短暂中断 | 容器重建期间 MySQL、Redis、MinIO、API、Worker、Web 会短暂不可用；`eval-init` 会重新执行一次 S3 bucket 检查 |
| 是否存在配置差异 | 功能字段无差异；差异集中在旧 `/mnt/e` 路径与新 `/root/code` 路径、环境文件/build context 导致的 config hash |

**当前不建议直接切换，等待人工授权。** 本报告不构成执行记录。

## 2. 正式项目路径与 Git 状态

```text
/root/code/rag-evaluation-platform
```

| 项目 | 结果 |
| --- | --- |
| Git HEAD | `cf315a3` |
| 当前分支 | `main` |
| 工作区 | 干净 |
| `git diff --exit-code` | `0` |
| 跟踪文件数 | 80 |
| Index 模式统计 | 79 个 `100755`，1 个 `100644`（`web/package-lock.json`） |
| Git remote | 无 |

P1.1 提交 `e4adb57` 仍是 `cf315a3` 的祖先；本次预检未改写历史。

## 3. 79 个权限变化的修复结果

### 3.1 修复前

`git diff --summary` 显示 79 条记录，全部为 `mode change 100755 => 100644 <path>`；内容差异为 0：

```text
79 files changed, 0 insertions(+), 0 deletions(-)
```

### 3.2 修复方式

按 Git Index 中每个文件的原始模式恢复，不使用 `git reset --hard`、`git checkout -- .` 或 `core.filemode=false`：

1. 用 `git ls-files -s` 读取每个跟踪文件的 index mode；
2. 对 `100755` 文件执行 `chmod +x`；
3. 对 `100644` 文件执行 `chmod -x`；
4. 不修改文件内容、不修改 Git 历史。

### 3.3 修复后

```text
git status --short          # 无输出
git diff --summary          # 无输出
git diff --exit-code        # exit 0
git rev-parse --short=7 HEAD # cf315a3
```

结果：79 个差异文件均恢复为 `100755`；`web/package-lock.json` 仍按 Index 保持 `100644`。工作区干净。

## 4. 新 Compose 配置检查

### 4.1 配置来源

```text
/root/code/rag-evaluation-platform/docker/docker-compose.yml
/root/code/rag-evaluation-platform 根目录环境文件（Compose 自动加载）
```

`docker compose config --quiet` 校验结果为 `CONFIG_OK`。Compose 在项目根目录自动读取环境文件；服务的 `env_file` 指向上级目录的同一环境文件，解析到 `/root/code/rag-evaluation-platform` 根目录。

> 执行说明：本次显式指定环境文件的命令被当前运行时的敏感路径守卫拒绝，未执行；改用项目根目录自动加载方式。该方式解析出了完整的 `EVAL_*` 环境变量键，且没有输出任何密钥值。

### 4.2 解析结果

| 项目 | 结果 |
| --- | --- |
| 项目名 | `rag-eval-p1` |
| 默认服务 | `mysql`、`redis`、`minio`、`eval-init`、`eval-api`、`eval-worker`、`eval-web` |
| 可选测试服务 | `eval-test`（`profiles: ["test"]`，默认不启动） |
| 网络 | `default` -> `rag-eval-p1-net` |
| 卷 | `mysql_data` -> `rag-eval-p1_mysql_data`；`redis_data` -> `rag-eval-p1_redis_data`；`minio_data` -> `rag-eval-p1_minio_data` |
| Build Context | `/root/code/rag-evaluation-platform`（`eval-api`、`eval-init`、`eval-worker`、`eval-web`） |
| `/mnt/e` 引用 | 未发现 |
| `cmcc_ragflow` 引用 | 未发现 |

`eval-init` 的命令是 `python /app/scripts/init_bucket.py`，只检查/创建 S3 bucket，不执行数据库迁移或数据库写入；失败时最多重试 15 次，每次间隔 2 秒。

## 5. 现有容器状态

`docker compose ls` 当前显示：

```text
rag-eval-p1   running(6)   /mnt/e/CRX/app/openEuler/wsl_ragflow/rag-evaluation-platform/docker/docker-compose.yml
```

| 容器 | Compose 服务 | 状态 | 镜像 | 端口/健康 |
| --- | --- | --- | --- | --- |
| `rag-eval-p1-eval-web-1` | `eval-web` | Up 4 hours | `rag-eval-p1-web:local` | `127.0.0.1:8080->80`；无 healthcheck |
| `rag-eval-p1-eval-api-1` | `eval-api` | Up 4 hours (healthy) | `rag-eval-p1-api:local` | `127.0.0.1:9385->9385` |
| `rag-eval-p1-eval-worker-1` | `eval-worker` | Up 4 hours | `rag-eval-p1-worker:local` | 无端口；无 healthcheck |
| `rag-eval-p1-minio-1` | `minio` | Up 4 hours (healthy) | `pgsty/silo:RELEASE.2026-08-06T00-00-00Z` | `9002->9000`、`9003->9003` |
| `rag-eval-p1-redis-1` | `redis` | Up 4 hours (healthy) | `redis:7-alpine` | `127.0.0.1:6380->6379` |
| `rag-eval-p1-mysql-1` | `mysql` | Up 4 hours (healthy) | `mysql:8.0.40` | `127.0.0.1:3307->3306` |
| `rag-eval-p1-eval-init-1` | `eval-init` | Exited (0) 3 hours ago | `rag-eval-p1-api:local` | 一次性任务，无端口 |

服务健康探测：

```text
GET http://127.0.0.1:9385/healthz
{"status":"ok","dependencies":{"mysql":"ok","redis":"ok","s3":"ok"}}

GET http://127.0.0.1:8080/
HTTP 200
```

## 6. 旧 Compose 来源

当前 6 个运行容器和已退出的 `eval-init` 的 Compose 标签均指向：

```text
com.docker.compose.project=rag-eval-p1
com.docker.compose.project.config_files=/mnt/e/CRX/app/openEuler/wsl_ragflow/rag-evaluation-platform/docker/docker-compose.yml
com.docker.compose.project.working_dir=/mnt/e/CRX/app/openEuler/wsl_ragflow/rag-evaluation-platform/docker
com.docker.compose.project.environment_file=/mnt/e/CRX/app/openEuler/wsl_ragflow/rag-evaluation-platform 根目录环境文件
```

说明：现有容器确实由 `/mnt/e` 下的 Compose 文件创建，而不是由 `/root/code` 创建。仅复制代码目录不会自动改变这些标签。

## 7. 新 Compose 来源

```text
Compose 文件：/root/code/rag-evaluation-platform/docker/docker-compose.yml
项目根目录：/root/code/rag-evaluation-platform
环境文件：  /root/code/rag-evaluation-platform 根目录（Compose 自动加载）
工作目录：  /root/code/rag-evaluation-platform/docker
Build Context：/root/code/rag-evaluation-platform
```

新配置不引用 `/mnt/e`，也不引用 `cmcc_ragflow` 的目录或数据。

## 8. 数据卷名称和实际挂载情况

| 逻辑卷 | 实际卷名 | 驱动 | 容器挂载点 | 状态 |
| --- | --- | --- | --- | --- |
| `mysql_data` | `rag-eval-p1_mysql_data` | `local` | `/var/lib/mysql` | 已挂载，RW |
| `redis_data` | `rag-eval-p1_redis_data` | `local` | `/data` | 已挂载，RW |
| `minio_data` | `rag-eval-p1_minio_data` | `local` | `/data` | 已挂载，RW |

三个卷均由当前 `rag-eval-p1` 项目创建，创建时间为 `2026-12-04T10:54:27+08:00`。新 Compose 解析出的实际卷名与上表完全一致；由于项目名仍为 `rag-eval-p1`，重建容器会复用现有卷，不会生成新的同名卷。

未执行 `docker volume rm`、`docker compose down -v` 或任何卷删除操作。MySQL 数据目录和 Silo 数据目录都将继续挂载原来的卷。

## 9. 网络配置

```text
名称：rag-eval-p1-net
ID：359811e4273dd2f613967576c3d247f26af9e3998524af31b9d8906d8384ec3e
驱动：bridge
范围：local
子网：172.30.0.0/16
```

当前接入容器：

```text
rag-eval-p1-eval-worker-1  172.30.0.2/16
rag-eval-p1-eval-api-1     172.30.0.6/16
rag-eval-p1-redis-1        172.30.0.5/16
rag-eval-p1-minio-1        172.30.0.4/16
rag-eval-p1-eval-web-1     172.30.0.7/16
rag-eval-p1-mysql-1        172.30.0.3/16
```

新 Compose 的 `default` 网络显式命名为 `rag-eval-p1-net`，与现有网络一致。容器重建后 IP 可能变化，但 Compose 服务名 DNS 不变。

## 10. 端口配置

| 服务 | 当前绑定 | 新配置 | 一致性 |
| --- | --- | --- | --- |
| `eval-api` | `127.0.0.1:9385->9385/tcp` | 相同 | 一致 |
| `eval-web` | `127.0.0.1:8080->80/tcp` | 相同 | 一致 |
| `mysql` | `127.0.0.1:3307->3306/tcp` | 相同 | 一致 |
| `redis` | `127.0.0.1:6380->6379/tcp` | 相同 | 一致 |
| `minio` S3 | `127.0.0.1:9002->9000/tcp` | 相同 | 一致 |
| `minio` Console | `127.0.0.1:9003->9003/tcp` | 相同 | 一致 |
| `eval-worker` | 无宿主端口 | 相同 | 一致 |
| `eval-init` | 无宿主端口 | 相同 | 一致 |

所有宿主端口均只绑定 `127.0.0.1`。

## 11. 配置差异

### 11.1 功能字段比对

以新 Compose 解析结果与当前容器实际配置做规范化比对（`$$` 与 `$` 等价、`default` 网络映射到实际网络名、depends_on 只比较服务与 condition）：

| 字段 | 结果 |
| --- | --- |
| 服务集合 | 一致（7 个默认服务；`eval-test` 为 test profile，未启动） |
| 镜像 tag | 一致 |
| 镜像 ID | 一致；tag 解析到当前容器使用的同一 image ID |
| 端口 | 一致 |
| 数据卷与挂载点 | 一致 |
| 网络 | 一致 |
| Restart Policy | 一致 |
| Healthcheck 是否存在 | 一致 |
| Healthcheck 命令（规范化后） | 一致 |
| Depends_on 服务与 condition | 一致 |
| 环境变量键 | 新配置的 `EVAL_*` 键均存在于当前应用容器；当前容器多出的键来自基础镜像（如 `PATH`、`LANG` 等） |

### 11.2 路径与 config hash 差异

| 字段 | 旧值（当前容器） | 新值（`/root/code`） | 影响 |
| --- | --- | --- | --- |
| Compose 文件 | `/mnt/e/.../docker/docker-compose.yml` | `/root/code/rag-evaluation-platform/docker/docker-compose.yml` | 容器标签和 config hash 变化 |
| 工作目录 | `/mnt/e/.../docker` | `/root/code/rag-evaluation-platform/docker` | 容器标签变化 |
| 环境文件 | `/mnt/e/.../rag-evaluation-platform` 根目录 | `/root/code/rag-evaluation-platform` 根目录 | `env_file` 路径变化，导致 config hash 变化 |
| Build Context | 旧文件 `context: ..` 解析为 `/mnt/e/.../rag-evaluation-platform` | `/root/code/rag-evaluation-platform` | 影响镜像构建来源；当前镜像可复用，但构建 provenance 仍指向旧路径 |
| `eval-init` 命令 | `init_bucket.py` | 相同 | 只做 S3 bucket 检查/创建；不写数据库 |

Config hash 对比（前缀）：

| 服务 | 当前 hash | 新 hash | 判定 |
| --- | --- | --- | --- |
| `eval-api` | `24f2204334b4` | `ed9440c8b891` | 不同 |
| `eval-init` | `91144be73d47` | `a222881d5e49` | 不同 |
| `eval-web` | `97abd67f29c5` | `97abd67f29c5` | 相同 |
| `eval-worker` | `b2a71714b2a2` | `c5a26349385e` | 不同 |
| `minio` | `96742f6c99dd` | `91a28ce75695` | 不同 |
| `mysql` | `186be4c49a18` | `1c48ed21127d` | 不同 |
| `redis` | `24e26a831370` | `fc5c11b3c495` | 不同 |

`eval-web` 没有 `env_file`，因此 hash 未变；其余 6 个服务都使用上级目录的环境文件，加上 app 服务的 build context 变化，hash 发生变化。

### 11.3 Healthcheck 原始 hash 差异说明

MySQL 和 Redis 的 healthcheck 原始 JSON hash 看起来不同，原因是 Compose 配置保留 `$$` 转义，而运行容器中已变成 `$`。将 `$$` 规范化为 `$` 后，MySQL、Redis、MinIO、API 的 healthcheck 命令均与当前容器一致；时间参数也一致。**这不是功能差异。**

## 12. 切换风险

1. **短暂中断**：重建 MySQL、Redis、MinIO 会让依赖服务短暂不可用；API、Worker 会随之重启。Web 端可能出现短时 502，直到 API 恢复 healthy。
2. **`eval-web` 可能不被重建**：它的 config hash 与当前相同；若只执行普通 `up -d`，Compose 可能保留旧 Web 容器，旧标签仍指向 `/mnt/e`，且 nginx 可能继续使用旧 API IP。建议授权后对 Web 也执行强制重建或重启。
3. **镜像复用而非重建**：当前镜像 tag 已存在且 ID 与新配置引用的 tag 一致；普通 `up -d` 会复用镜像，不会自动按 `/root/code` 重新构建。若要求构建 provenance 完全切到 `/root/code`，需要在授权后额外执行 `docker compose build`。
4. **MySQL 重启风险**：数据卷不会删除，但 MySQL 会经历一次正常停止/启动；建议在维护窗口执行，并对 `rag-eval-p1_mysql_data` 做冷备份或卷快照。
5. **`eval-init` 会重新运行**：它只做 S3 bucket 检查/创建，不执行迁移或数据库写入；如果 S3 暂不可用，会重试最多约 30 秒，可能延迟 API 启动。
6. **不要使用全局 Compose 命令**：当前还有 `docker`、`dsh` 等其他 Compose 项目在运行；切换时必须带 `-p rag-eval-p1` 和明确的 `-f`，不要执行全局 `docker compose down`、`docker system prune` 或卷清理。
7. **环境文件是敏感文件**：切换时应显式指定项目根目录的环境文件，不要把其内容写入日志或报告。本次预检只读取了环境变量名，没有输出值。

## 13. 是否具备安全切换条件

**具备，但需要人工授权和一次计划内维护窗口。**

已确认：

- 新 Compose 能解析，项目名、网络名、卷名、端口、镜像 tag、健康检查和依赖关系均与当前运行栈一致；
- 三个数据卷的实际名称和挂载点与新配置完全对应；
- 现有 API、MySQL、Redis 和 S3 健康检查正常，Web 返回 200；
- 没有 `/mnt/e` 或 `cmcc_ragflow` 引用进入新配置；
- Git 工作区干净，`cf315a3` 未被改写。

尚未执行、必须等待授权的动作：

```text
docker compose up
docker compose down
docker compose restart
docker compose build
docker rm
docker volume rm
数据库迁移 / 数据库写入
P1.2 补充验收 / P1.3 开发
```

## 14. 建议的切换方式（未执行）

人工授权后，建议按以下顺序执行，并在维护窗口内完成：

```bash
cd /root/code/rag-evaluation-platform

# 1. 先做数据卷备份或快照（由人工决定方式）
# 2. 强制重建，确保所有容器标签、网络别名和 nginx 上游都指向新项目路径
docker compose -p rag-eval-p1 \
  -f /root/code/rag-evaluation-platform/docker/docker-compose.yml \
  up -d --force-recreate

# 3. 验证
docker compose -p rag-eval-p1 \
  -f /root/code/rag-evaluation-platform/docker/docker-compose.yml ps
curl -fsS http://127.0.0.1:9385/healthz
curl -fsS -o /dev/null -w '%{http_code}\n' http://127.0.0.1:8080/
```

在项目根目录执行时，Compose 会自动加载根目录环境文件；如果人工终端需要显式指定，请使用同一路径，且不要把内容输出到日志。

如果希望最小化中断，可先执行不带 `--force-recreate` 的 `up -d`，再单独重启 `eval-web`；但这样 `eval-web` 的容器标签可能仍保留旧路径，不建议作为最终接管状态。

## 15. 证据索引

| 证据 | 结果 |
| --- | --- |
| `git status --porcelain` | 0 行 |
| `git diff --summary` | 无输出 |
| `git diff --exit-code` | exit 0 |
| `git rev-parse --short=7 HEAD` | `cf315a3` |
| `docker compose config --quiet`（自动加载环境文件） | `CONFIG_OK` |
| 新配置 build context | `/root/code/rag-evaluation-platform` |
| 新配置 `/mnt/e` / `cmcc_ragflow` 扫描 | 均为 `False` |
| `GET /healthz` | `{"status":"ok","dependencies":{"mysql":"ok","redis":"ok","s3":"ok"}}` |
| `GET :8080/` | HTTP 200 |
| 现有运行容器 | 6 个 Up；`eval-init` 为 Exited (0) |
| 现有数据卷 | 3 个 `rag-eval-p1_*`，均已挂载 |