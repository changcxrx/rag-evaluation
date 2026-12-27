# 独立评测平台部署架构

> 配套：`docs/architecture.md`、`docs/api-contract.md`、`docs/database-design.md`
> 状态：P0 设计稿，待审核
> 目标：单机 Docker Compose 可落地，同时支持外部 MySQL/Redis/S3

---

## 1. 部署拓扑

```
                         Internet / 内网
                               │
                     ┌─────────▼──────────┐
                     │  nginx (eval-web)   │  443
                     │  / → React SPA      │
                     │  /api/v1 → eval-api │
                     └─────────┬───────────┘
                               │ 9385 (internal)
                     ┌─────────▼───────────┐
                     │  eval-api (FastAPI) │  9385
                     │  - auth             │
                     │  - target catalog   │
                     │  - run orchestration│
                     │  - RAG execution    │
                     │  - internal worker  │
                     └──┬────────┬─────────┘
                        │        │
          ┌─────────────▼──┐  ┌──▼──────────────┐
          │ MySQL 8 rag_eval│  │ Redis 7         │
          │ 3306            │  │ 6379 / db 1     │
          └─────────────────┘  └──┬──────────────┘
                                  │ eval:queue
                        ┌─────────▼──────────┐
                        │ eval-worker × N     │
                        │ DeepEval + Judge    │
                        └─────────┬──────────┘
                                  │ HTTPS
          ┌───────────────────────▼───────────────────────┐
          │ Target A / B / C（各自独立部署的 Go RAG 服务） │
          └───────────────────────────────────────────────┘

          ┌─────────────────┐
          │ MinIO / S3       │  rag-eval-datasets
          └─────────────────┘
```

**启动顺序不依赖任何 Target**：eval-api 只检查 MySQL/Redis/S3；Target 不可达只影响新建 Run 与执行，不影响登录、数据集、历史报告。

---

## 2. 部署单元

| 单元 | 镜像 | 端口 | 副本 | 说明 |
|---|---|---|---|---|
| `eval-web` | nginx + 静态 SPA | 443/80 | 1+ | TLS 终止、反代 `/api/v1` |
| `eval-api` | `rag-eval-api` | 9385 | 1（首版） | 无状态；可扩多副本，需共享限流 |
| `eval-worker` | `rag-eval-worker` | — | 1–N | 只消费 Redis，不暴露端口 |
| `mysql` | mysql:8.0 | 3306 | 1（或外部） | 独立库 `rag_eval` |
| `redis` | redis:7 | 6379 | 1（或外部） | 独立 DB/前缀 |
| `minio` | `pgsty/silo`（P1.1 实际） | 9000/9001 | 1（或外部 S3） | Bucket `rag-eval-datasets`；**不是官方 MinIO 镜像**，仅使用 S3 对象 API |

首版不引入 Kubernetes；Keep it simple。

> P1.2 的 S3 契约测试只验证 put/get/list/delete 与 SHA-256，不依赖 MinIO 专有接口。实际运行镜像为 `pgsty/silo:RELEASE.2026-08-06T00-00-00Z`。

---

## 3. Docker Compose（参考）

```yaml
name: rag-eval

services:
  mysql:
    image: mysql:8.0
    command: >
      --character-set-server=utf8mb4
      --collation-server=utf8mb4_0900_ai_ci
      --default-time-zone=+00:00
    environment:
      MYSQL_ROOT_PASSWORD: ${EVAL_MYSQL_ROOT_PASSWORD}
      MYSQL_DATABASE: ${EVAL_MYSQL_DATABASE:-rag_eval}
      MYSQL_USER: ${EVAL_MYSQL_USER:-rag_eval}
      MYSQL_PASSWORD: ${EVAL_MYSQL_PASSWORD}
    volumes:
      - mysql-data:/var/lib/mysql
      - ./backup:/backup
    healthcheck:
      test: ["CMD-SHELL", "MYSQL_PWD=$${EVAL_MYSQL_ROOT_PASSWORD} mysqladmin ping -h 127.0.0.1 -u root --silent"]
      interval: 10s
      timeout: 5s
      retries: 12
    ports:
      - "127.0.0.1:3307:3306"

  redis:
    image: redis:7
    command: ["redis-server", "--appendonly", "yes", "--requirepass", "${EVAL_REDIS_PASSWORD}"]
    volumes:
      - redis-data:/data
    healthcheck:
      test: ["CMD-SHELL", "REDISCLI_AUTH=$${EVAL_REDIS_PASSWORD} redis-cli ping | grep -q PONG"]
      interval: 10s
      timeout: 5s
      retries: 12
    ports:
      - "127.0.0.1:6380:6379"

  minio:
    image: pgsty/silo:RELEASE.2026-08-06T00-00-00Z
    command: server /data --console-address ":9001"
    environment:
      MINIO_ROOT_USER: ${EVAL_S3_ACCESS_KEY}
      MINIO_ROOT_PASSWORD: ${EVAL_S3_SECRET_KEY}
    volumes:
      - minio-data:/data
    healthcheck:
      test: ["CMD-SHELL", "curl -f http://127.0.0.1:9000/minio/health/live || exit 1"]
      interval: 10s
      timeout: 5s
      retries: 12
    ports:
      - "127.0.0.1:9002:9000"
      - "127.0.0.1:9003:9001"

  eval-api:
    build:
      context: ..
      dockerfile: docker/Dockerfile.api
    env_file: ../.env
    environment:
      EVAL_MYSQL_HOST: mysql
      EVAL_REDIS_HOST: redis
      EVAL_S3_ENDPOINT: http://minio:9000
    depends_on:
      mysql:
        condition: service_healthy
      redis:
        condition: service_healthy
      minio:
        condition: service_healthy
    healthcheck:
      test: ["CMD", "python", "-c", "import urllib.request;urllib.request.urlopen('http://127.0.0.1:9385/healthz')"]
      interval: 15s
      timeout: 5s
      retries: 10
    ports:
      - "127.0.0.1:9385:9385"

  eval-worker:
    build:
      context: ..
      dockerfile: docker/Dockerfile.worker
    env_file: ../.env
    environment:
      EVAL_API_BASE: http://eval-api:9385
      EVAL_REDIS_HOST: redis
      EVAL_WORKER_TOKEN: ${EVAL_WORKER_TOKEN}
      EVAL_WORKER_PROCESSES: ${EVAL_WORKER_PROCESSES:-2}
      EVAL_JUDGE_MODE: proxy
    depends_on:
      eval-api:
        condition: service_healthy
      redis:
        condition: service_healthy
    deploy:
      replicas: 1

  eval-web:
    build:
      context: ..
      dockerfile: docker/Dockerfile.web
    depends_on:
      eval-api:
        condition: service_healthy
    ports:
      - "8080:80"

volumes:
  mysql-data:
  redis-data:
  minio-data:
```

> `EVAL_JUDGE_MODE=proxy` 表示 Worker 不直接持有 Judge Key，通过 eval-api 的 `/internal/judge/score` 调用。首版也可用短时 token 模式，见第 8 节。

### 3.1 外部依赖模式

生产建议把 MySQL/Redis/S3 独立部署：

```yaml
# docker-compose.external.yml
services:
  eval-api:
    environment:
      EVAL_MYSQL_HOST: ${EVAL_MYSQL_HOST}
      EVAL_REDIS_HOST: ${EVAL_REDIS_HOST}
      EVAL_S3_ENDPOINT: ${EVAL_S3_ENDPOINT}
  eval-worker:
    environment:
      EVAL_REDIS_HOST: ${EVAL_REDIS_HOST}
```

不启动内置 mysql/redis/minio；用 `-f docker-compose.yml -f docker-compose.external.yml` 覆盖。

---

## 4. 环境变量

### 4.1 通用

| 变量 | 必填 | 默认 | 说明 |
|---|---|---|---|
| `EVAL_ENV` | 是 | `production` | `development`/`production` |
| `EVAL_LOG_LEVEL` | 否 | `INFO` | 结构化日志级别 |
| `EVAL_MASTER_KEY` | 是 | — | 32 字节 base64；加密 Target Token/Judge Key/Prompt |
| `EVAL_MASTER_KEY_ID` | 否 | `k1` | 密钥版本 |
| `EVAL_PUBLIC_BASE_URL` | 是 | — | 对外地址，用于链接/回调 |
| `EVAL_ALLOW_PRIVATE_TARGETS` | 否 | `0` | 是否允许私网 Target；生产默认禁止 |

### 4.2 数据库

| 变量 | 默认 | 说明 |
|---|---|---|
| `EVAL_MYSQL_HOST` | `127.0.0.1` | MySQL 地址 |
| `EVAL_MYSQL_PORT` | `3306` | 端口 |
| `EVAL_MYSQL_DATABASE` | `rag_eval` | 库名；集成测试必须使用 `rag_eval_test` |
| `EVAL_MYSQL_USER` | `rag_eval` | 账号 |
| `EVAL_MYSQL_PASSWORD` | — | 密码 |
| `EVAL_MYSQL_CONNECT_TIMEOUT` | `3` | 连接超时（秒） |

> P1.1/P1.2 尚未实现连接池；上表以实际 `eval_platform.config.Settings` 为准。

### 4.3 Redis

| 变量 | 默认 | 说明 |
|---|---|---|
| `EVAL_REDIS_HOST` | `127.0.0.1` | — |
| `EVAL_REDIS_PORT` | `6379` | — |
| `EVAL_REDIS_DB` | `1` | 与 RAGFlow 缓存分开 |
| `EVAL_REDIS_PASSWORD` | — | — |
| `EVAL_STREAM` | `eval:queue` | 任务流 |
| `EVAL_GROUP` | `eval:workers` | 消费组 |
| `EVAL_DLQ` | `eval:queue:dead` | 死信 |
| `EVAL_MAX_ATTEMPTS` | `3` | 批次重试 |
| `EVAL_METRIC_MAX_ATTEMPTS` | `2` | 指标重试 |
| `EVAL_RECLAIM_IDLE_MS` | `60000` | XAUTOCLAIM |
| `EVAL_HEARTBEAT_INTERVAL` | `15` | 秒 |

### 4.4 API / Worker

| 变量 | 默认 | 说明 |
|---|---|---|
| `EVAL_API_PORT` | `9385` | 监听端口 |
| `EVAL_API_WORKERS` | `2` | Uvicorn worker 数 |
| `EVAL_JWT_SECRET` | — | 至少 32 字节 |
| `EVAL_MASTER_KEY` | — | 32 字节 base64，Target 凭据 AES-256-GCM 主密钥 |
| `EVAL_TARGET_DEFAULT_TIMEOUT_MS` | `60000` | Target 默认总超时 |
| `EVAL_JWT_ACCESS_TTL` | `900` | 秒 |
| `EVAL_JWT_REFRESH_TTL` | `604800` | 秒 |
| `EVAL_WORKER_TOKEN` | — | Worker 凭据（哈希存库） |
| `EVAL_API_BASE` | `http://eval-api:9385` | Worker 访问 API |
| `EVAL_WORKER_PROCESSES` | `2` | Worker 进程数 |
| `EVAL_TARGET_MAX_CONCURRENCY` | `4` | 每 Target 默认并发（计划值） |
| `EVAL_EXEC_IDEMPOTENCY_TTL` | `3600` | 秒 |
| `EVAL_JUDGE_MODE` | `proxy` | `proxy`/`direct`/`mock` |
| `EVAL_JUDGE_TIMEOUT` | `120` | 秒 |

### 4.5 S3

| 变量 | 默认 | 说明 |
|---|---|---|
| `EVAL_S3_ENDPOINT` | — | MinIO/S3 地址 |
| `EVAL_S3_REGION` | `us-east-1` | — |
| `EVAL_S3_ACCESS_KEY` | — | — |
| `EVAL_S3_SECRET_KEY` | — | — |
| `EVAL_S3_BUCKET` | `rag-eval-datasets` | — |
| `EVAL_S3_SECURE` | `1` | HTTPS |

### 4.6 前端

| 变量 | 默认 | 说明 |
|---|---|---|
| `VITE_API_BASE` | `/api/v1` | 浏览器访问前缀 |
| `VITE_APP_TITLE` | `RAG 评测平台` | — |

---

## 5. 镜像与构建

### 5.1 Dockerfile.api（要点）

```dockerfile
FROM python:3.13-slim AS base
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app
COPY requirements-api.lock .
RUN pip install --no-cache-dir -r requirements-api.lock
COPY src ./src
COPY migrations ./migrations
COPY scripts ./scripts
ENV PYTHONPATH=/app/src
EXPOSE 9385
CMD ["uvicorn", "eval_api.main:app", "--host", "0.0.0.0", "--port", "9385"]
```

### 5.2 Dockerfile.worker（要点）

```dockerfile
FROM python:3.13-slim
WORKDIR /app
COPY requirements-worker.lock .
RUN pip install --no-cache-dir -r requirements-worker.lock
COPY src ./src
ENV PYTHONPATH=/app/src
CMD ["python", "-m", "eval_worker.main"]
```

> Worker 镜像必须锁定 DeepEval 4.3.4；离线环境使用 `wheelhouse/` 与 `--no-index`，与现有部署方式一致。

### 5.3 Dockerfile.web

```dockerfile
FROM node:20-alpine AS build
WORKDIR /web
COPY web/package*.json ./
RUN npm ci
COPY web .
RUN npm run build

FROM nginx:1.27-alpine
COPY docker/nginx/eval.conf /etc/nginx/conf.d/default.conf
COPY --from=build /web/dist /usr/share/nginx/html
```

---

## 6. Nginx

```nginx
server {
    listen 80;
    server_name _;

    root /usr/share/nginx/html;
    index index.html;

    location /api/v1/ {
        proxy_pass http://eval-api:9385;
        proxy_http_version 1.1;
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
        proxy_read_timeout 120s;
        client_max_body_size 60m;   # 数据集上传上限 50MB
    }

    location /healthz {
        proxy_pass http://eval-api:9385/healthz;
    }

    location / {
        try_files $uri $uri/ /index.html;
    }
}
```

生产在 eval-web 前再加一层 TLS 终止（443），或直接使用该 server 配置证书。

---

## 7. 初始化与升级

### 7.1 首次部署

```bash
# 1. 准备环境
cp .env.example .env
$EDITOR .env          # 设置密码、Master Key、JWT Secret

# 2. 启动基础设施
docker compose -f docker/docker-compose.yml up -d mysql redis minio

# 3. 迁移数据库（空库初始化；先 dry-run 检查）
docker compose run --rm eval-api python scripts/migrate.py --dry-run
docker compose run --rm eval-api python scripts/migrate.py
docker compose run --rm eval-api python scripts/migrate.py --verify

# 4. 创建默认 Workspace（不创建用户/密码）
docker compose run --rm eval-api python scripts/seed.py

# 5. 启动服务
docker compose up -d eval-api eval-worker eval-web

# 6. 验证
curl -fsS http://127.0.0.1:9385/healthz
curl -fsS http://127.0.0.1:8080/
```

> P1.2 的 seed 只创建 `default` Workspace，不创建管理员或任何默认密码。管理员引导、登录和用户 CRUD 属于后续阶段。
>
> API 启动不会自动迁移；必须先执行上面的 `migrate.py`。

独立测试库：

```bash
make test-db
# 等价于在 eval-api 一次性容器中执行 scripts/init_test_db.py
```

`rag_eval_test` 与 `rag_eval` 分离；集成测试会拒绝不以 `_test` 结尾的库名。

### 7.2 升级

```bash
# 1. 备份
docker compose exec mysql mysqldump -uroot -p"$MYSQL_ROOT_PASSWORD" \
  --single-transaction rag_eval > backup/rag_eval_$(date +%F_%H%M).sql

# 2. 拉取新镜像/代码
docker compose build eval-api eval-worker eval-web

# 3. 迁移（向前兼容；--check 为 dry-run 别名）
docker compose run --rm eval-api python scripts/migrate.py --check
docker compose run --rm eval-api python scripts/migrate.py
docker compose run --rm eval-api python scripts/migrate.py --verify

# 4. 滚动
docker compose up -d eval-api eval-worker eval-web
```

迁移遵循“先加列/表，后切代码，最后删旧列”的扩展-收缩模式；禁止在同一次发布中既改语义又删字段。

---

## 8. 凭据与安全

### 8.1 Target 凭据

- 每个 Target 一个服务 Token；平台加密存储。
- 轮换：`POST /targets/{id}/credentials:rotate`；旧 Token 在 Target 侧保留重叠期。
- Worker 不持有 Target Token。
- 日志只输出指纹（sha256 前 16 位）。

### 8.2 Judge Key

两种模式：

| 模式 | 流程 | 适用 |
|---|---|---|
| `proxy`（推荐） | Worker → eval-api `/internal/judge/score` → Judge | Key 不下发 |
| `direct` | eval-api 签发 5 分钟短时 token → Worker 直连 Judge | 大规模、低延迟 |

首版用 `proxy`；`direct` 在 P3 视吞吐决定。

### 8.3 SSRF 防护

- 仅允许 `https`（`EVAL_ENV=development` 可 `http`）。
- 解析 `base_url` 的 DNS，拒绝：
  - `127.0.0.0/8`、`::1`
  - `10.0.0.0/8`、`172.16.0.0/12`、`192.168.0.0/16`
  - `169.254.0.0/16`（云元数据）
  - `0.0.0.0/8`、组播/保留地址
- 禁止 3xx 重定向；如必须，逐跳重新校验。
- 可配置域名白名单 `EVAL_TARGET_ALLOWLIST`。
- 生产建议通过固定出站代理访问 Target，代理侧再做 ACL。

### 8.4 传输与静态数据

- 对外 HTTPS（TLS 1.2+）。
- Target 调用默认校验证书；自签环境显式 `verify_tls=0` 并记录审计。
- 数据库/对象存储启用静态加密（云盘/桶策略）。
- Prompt 快照加密存储；API 默认返回脱敏预览。

---

## 9. 网络与端口

| 来源 | 目标 | 端口 | 用途 |
|---|---|---|---|
| 用户 | eval-web | 443 | UI/API |
| eval-web | eval-api | 9385 | 反代 |
| eval-api | MySQL | 3306 | 读写 |
| eval-api | Redis | 6379 | 入队/状态 |
| eval-api | S3 | 9000/443 | 数据集文件 |
| eval-api | Target | 443/9384 | RAG 执行 |
| eval-worker | eval-api | 9385 | 计划/回写/Judge 代理 |
| eval-worker | Redis | 6379 | 消费 |

**禁止**：eval-api/worker 访问 Target 的 MySQL/Redis/ES；网络策略应显式拒绝。

---

## 10. 资源与容量

### 10.1 首版建议

| 服务 | CPU | 内存 | 磁盘 |
|---|---|---|---|
| eval-api | 2 vCPU | 2 GB | — |
| eval-worker | 2 vCPU / 进程 | 2–4 GB / 进程 | — |
| MySQL | 2 vCPU | 4 GB | 100 GB |
| Redis | 1 vCPU | 1 GB | 10 GB |
| MinIO | 1 vCPU | 1 GB | 按数据集 |

DeepEval 是主要内存消耗；每个 Worker 进程建议 ≤2 并发评分。RAG 并发由 eval-api 的 Target 信号量控制。

### 10.2 扩容

- Worker：增加副本或 `EVAL_WORKER_PROCESSES`；消费组自动分摊。
- eval-api：多副本时需把“每 Target 并发”改为 Redis 令牌桶，避免副本各自放大。
- MySQL：先加索引/连接池，再考虑只读副本（报告读）。

---

## 11. 可观测性

### 11.1 日志

结构化 JSON，字段：

```
ts, level, service, request_id, trace_id, workspace_id, target_id, run_id,
case_id, event, status, latency_ms, error_code
```

禁止：Token、api_key、完整问题/答案（除非显式开启审计）。

### 11.2 指标（可选）

`/metrics` 暴露：

- `eval_runs_total{status}`
- `eval_cases_total{status}`
- `eval_target_requests_total{target,status}`
- `eval_target_latency_seconds{target}`
- `eval_queue_length`
- `eval_worker_inflight`

### 11.3 告警

| 条件 | 级别 |
|---|---|
| eval-api `/healthz` 连续 3 次失败 | P1 |
| 队列积压 > 1000 或最老消息 > 10 分钟 | P2 |
| Target 连续探测失败 > 5 分钟 | P2 |
| `scoring_failed` 比例 > 20% | P2 |
| 磁盘 > 80% | P2 |

### 11.4 健康检查

```json
GET /healthz
{
  "status": "ok",
  "version": "0.1.0",
  "checks": {
    "db": "ok",
    "redis": "ok",
    "s3": "ok"
  }
}
```

- 不检查 Target；Target 健康单独展示。
- 依赖失败返回 503，便于编排系统重启。

---

## 12. 备份与灾难恢复

| 对象 | 策略 |
|---|---|
| MySQL | 每日全量 + binlog；保留 14 天 |
| Redis | AOF；仅队列可丢（可从 DB 重建未完成批次） |
| MinIO | 版本化 + 每日清单；跨桶复制可选 |
| 配置 | `.env` 加密备份（不含明文密钥） |

恢复顺序：MySQL → S3 → Redis → eval-api → eval-worker → eval-web。

RPO ≤ 1 小时，RTO ≤ 2 小时（首版单机）。

---

## 13. 多 Target 接入清单

1. 在 Target 侧创建服务 Token，绑定租户。
2. 平台注册：
   - 名称
   - Base URL
   - Token
   - 超时/并发
3. 点击“测试连接”，确认：
   - `/version` 200
   - `/capabilities` 返回预期能力
   - 助手/知识库列表非空
4. 选择助手创建 1 个 3-case 试跑。
5. 检查报告：answer/context/knowledge/rankings/latency。
6. 若能力缺失（如 `prompt_context=false`），确认 UI 标注且相关指标为 `not_applicable`。

**新版本接入**：实现 v1 → 注册 → 测试 → 试跑；不修改平台核心代码。

---

## 14. 上线验收清单

- [ ] 所有 Target 关闭时，`docker compose up` 正常，历史报告可打开。
- [ ] `EVAL_MYSQL_*` 指向 `rag_eval`，无 `rag_flow` 权限。
- [ ] Redis 使用独立 DB/前缀，RAGFlow 队列不受影响。
- [ ] 对象存储使用独立 Bucket，上传/下载/删除正常。
- [ ] 登录、角色、workspace 隔离正常。
- [ ] Target 凭据加密，API 不回显；日志无明文。
- [ ] SSRF 测试：注册 `http://127.0.0.1`、`http://169.254.169.254` 被拒绝。
- [ ] 迁移数据校验通过（见 migration-plan）。
- [ ] 关闭一个 Target 不影响其他 Target。
- [ ] 两个 Target 相同 `chat_id` 数据不串。
- [ ] 备份/恢复演练通过。
- [ ] 回滚演练通过。

---

## 15. 与 cmcc_ragflow 部署的关系

| 项 | 关系 |
|---|---|
| 端口 | 评测平台 9385/8080，与 9380/9383/9384 不冲突 |
| 进程 | 完全独立容器；可不在同一主机 |
| 数据库 | 不共享库；可同实例不同 database |
| Redis | 不共享 DB/前缀 |
| 对象存储 | 不共享 Bucket |
| 网络 | 只需访问 Target 的 HTTPS 端口 |
| 升级 | 任一方升级不要求另一方同步发布（契约兼容除外） |

> P5 切换后，`cmcc_ragflow` 的评测 API 可下线；在此之前两套系统可并行只读验证。
