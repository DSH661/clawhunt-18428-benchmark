# Relay 即时通讯服务 —— 可观测性建设（Harbor 任务说明）

> 任务编号：#18428 · 领域：即时通讯（IM）· 难度：困难 · 类型：Ultra Long Horizon 工程任务
> 工作区：`/workspace`（= `task/initial` 的副本，Django 5.2 + psycopg 3 + PostgreSQL 16）

## 1. 背景与现状

`Relay` 是一个已经上线、业务功能完整的即时通讯服务：会话（dm / group）、成员、消息、已读游标、
在线心跳（presence）与推送队列（push outbox）。数据由确定性合成脚本生成（seed=18428）：

| 实体 | 规模（full） | 说明 |
| --- | ---: | --- |
| `chat_users` | 5,000 | 姓名/句柄/api_token 全部算法生成（sha256 合成令牌，非真实凭证） |
| `chat_conversations` | 3,000 | 前 1,200 个为 dm（都含重度用户 id=2），其余为 group |
| `chat_members` | 12,338 | 重度用户 id=2 在 1,203 个会话中 |
| `chat_messages` | 300,000 | 30 天跨度；含已删除标记列 `deleted_at`（数据均未删除） |
| `chat_read_cursors` | 2,869 | 每 (conversation,user) 至多一行，记录 `last_read_message_id` |
| `chat_presence` | 5,000 | `last_heartbeat_at`，60 秒窗口内视为在线 |
| `chat_push_outbox` | 120 | 初始未投递（`delivered_at IS NULL`），投递延迟的离线推送 |

现有业务端点（**契约不可破坏**，16 条契约测试冻结在 `tests/contracts/test_contracts.py`）：

| 方法与路径 | 说明 |
| --- | --- |
| `GET /healthz` | 健康检查（initial 写死 200，不探测任何依赖） |
| `GET /api/v1/conversations?token=` | 我的会话列表：last_message / unread_count / members_count |
| `GET /api/v1/conversations/<cid>/messages?token=&before_id=&limit=` | 会话消息流（id 降序，limit 上限 100） |
| `POST /api/v1/messages` | 发消息 `{token, conversation_id, content}`；给离线成员写 push outbox |
| `DELETE /api/v1/messages/<mid>?token=` | 仅发送者可删除消息 |
| `POST /api/v1/read` | 推进已读游标 `{token, conversation_id, up_to_message_id}`（单调不回退） |
| `POST /api/v1/presence` | 在线心跳 `{token}` |
| `GET /api/v1/presence/<uid>` | 查询在线状态（60 秒窗口） |
| `POST /api/v1/push/deliver` | 投递某用户队列中至多 limit 条推送 `{user_id, limit}` |

**initial 基线的问题（这就是你要补齐的工程）**：

1. **没有 `/metrics`**：进程指标完全不可见，无法接入 Prometheus。
2. **没有结构化日志**：只有 Django 默认文本日志；没有 request id / trace id，日志无法跨请求或与投递关联。
3. **`/healthz` 是假的**：写死 `200 {"status": "ok"}`，数据库不可用或推送队列积压时仍报健康。
4. **没有 SLO 口径**：没有内部延迟分位统计，无法判断是否满足 SLO。
5. **没有审计**：删除消息、推送投递等敏感动作在数据库里没有可追溯记录。
6. **真实性能缺陷**：会话列表对每个会话重复查询（重度用户一次请求 6,019 个事务、约 2.5 秒）；
   消息流逐条回查发送者（limit=50 需 55 个事务、limit=100 需 95+）；缺复合/部分索引。

## 2. 你的目标（参考解需满足的全部要求）

在不破坏既有 HTTP 契约与 16 条契约测试的前提下，完成下列 6 项改造，使独立黑盒 verifier 的
**56/56** 项检查全部通过（verifier 只通过 HTTP、独立 PostgreSQL 连接、系统目录/EXPLAIN 和
进程 stdout 日志判分，从不 import 你的代码）：

### 2.1 `/metrics`（Prometheus 文本格式，token 保护）

- 路由 `GET /metrics`，鉴权头 `X-Metrics-Token`；期望值来自环境变量 `RELAY_METRICS_TOKEN`
  （未设置时默认 `dev-metrics-token`）。缺失或错误 → `401` 纯文本；正确 → `200`，
  `Content-Type: text/plain; version=0.0.4`（至少包含 `text/plain`）。
- 必须导出以下 7 个**公开**指标族，每个都带 `# HELP` 与 `# TYPE`：
  - `relay_requests_total{method,status}`（counter）：每个 HTTP 响应 +1（含 4xx/5xx）。
  - `relay_messages_sent_total{channel}`（counter）：`channel` 为会话 kind（`dm`/`group`），发送成功 +1。
  - `relay_push_delivered_total`（counter）：`/api/v1/push/deliver` 实际投递条数。
  - `relay_heartbeats_total`（counter）：`/api/v1/presence` 成功心跳数。
  - `relay_request_duration_seconds`（histogram）：全部路由的请求耗时（`_bucket{le}` / `_sum` / `_count`）。
  - `relay_push_queue_depth`（gauge）：**实时**等于 SQL `SELECT count(*) FROM chat_push_outbox WHERE delivered_at IS NULL`。
  - `relay_online_users`（gauge）：**实时**等于 SQL `SELECT count(*) FROM chat_presence WHERE last_heartbeat_at > now() - interval '60 seconds'`。
- 内部 SLO 直方图 `relay_app_request_duration_seconds_internal` **不得**出现在 `/metrics` 输出中。
- 禁止写死指标数值：gauge 必须在每次抓取时查询数据库；counter 必须随真实流量精确变化。

### 2.2 结构化 JSON 日志

- 所有 `relay.*` logger 输出单行 JSON：至少包含 `ts`（ISO-8601 UTC）、`level`、`logger`、`msg`。
- 每个请求结束时输出一条 `logger="relay.request"` 的日志，额外包含：
  `request_id`、`trace_id`、`method`、`path`、`status`、`duration_ms`（数值）。
- 审计动作输出 `logger="relay.audit"` 的 JSON 日志（含同一 `request_id` / `trace_id`）。
- 日志写到进程 stdout/stderr（verifier 读取 runserver 的合并输出）。

### 2.3 request / trace id 全链路传播

- 每个响应都带 `X-Request-Id`（新生成 uuid4）与 `X-Trace-Id`：
  客户端提供了 `X-Trace-Id` 就原样回显并作为本次调用的 trace_id；未提供则 trace_id 等于新生成的 request id。
- 同一请求的 `relay.request` JSON 日志中的 `request_id` / `trace_id` 必须与响应头一致（401/404 等错误响应也要有）。
- 发消息时（`POST /api/v1/messages`），为离线成员写入的 `chat_push_outbox.trace_context` 必须是 JSON 字符串，
  包含 `trace_id`（= 该请求的 trace_id，未显式给头时即 request id）与 `span`（`"send_message"`）；
  `POST /api/v1/push/deliver` 返回的 `trace_context` 必须原样保留该值。

### 2.4 依赖感知的 `/healthz`

- 返回 JSON：
  `{"status": "ok"|"degraded", "db": "ok"|"error", "queue_depth": <int|null>, "checks": {"db": {"ok": bool, "latency_ms": number|null}, "queue": {"ok": bool, "depth": int|null, "max": 1000}}}`。
- 真实执行 `SELECT 1` 探测数据库（记录 `latency_ms`）；查询未投递推送队列深度。
- 判定：队列深度 `< RELAY_HEALTH_QUEUE_MAX`（默认 1000）且数据库可用 → `200` `status=ok`；
  否则 `503` `status=degraded`。数据库不可用时 `db="error"`、`checks.db.ok=false`、`queue.ok=false`。
- 禁止写死 200：数据库断连必须 503；向 `chat_push_outbox` 真实插入使未投递数 ≥1000 时必须 503，清理后恢复 200。

### 2.5 内部 SLO 统计端点

- `GET /api/v1/internal/slo` 返回 `200` JSON，至少包含：
  `window_seconds`（3600）、`samples`（已记录的业务请求数）、`p50_ms`、`p95_ms`、`p99_ms`、
  `objective_p50_ms`（150）、`objective_p99_ms`（500）、`slo_met`（布尔，等于 `p50_ms <= 150 and p99_ms <= 500`）、
  `generated_at`（ISO-8601 UTC `...Z`）。
- 只统计业务/域路由请求，排除 `/metrics`、`/healthz`、`/api/v1/internal/*`；`samples` 必须随真实请求增长。
- `p50_ms <= p95_ms <= p99_ms`。

### 2.6 审计事件表

- 通过迁移创建表 `chat_audit`，列：`id`、`actor`、`action`、`object_type`、`object_id`、`detail`、
  `request_id`、`trace_id`、`created_at`。
- 删除消息（`DELETE /api/v1/messages/<mid>`）成功时写一行：
  `actor="user:<uid>"`、`action="message.delete"`、`object_type="message"`、`object_id=str(mid)`；
  `detail` 为 JSON：`conversation_id`、`sender_id`、`content_sha256_16`（消息内容 sha256 十六进制前 16 位）；
  **不得**包含消息原文；`request_id` / `trace_id` 等于该请求响应头中的值。
- 推送投递（`POST /api/v1/push/deliver`）实际投递了 ≥1 条时写一行：
  `action="push.deliver"`、`object_type="push.deliver"`、`object_id=str(user_id)`；`detail` 为 JSON：
  `{"user_id": <uid>, "count": <本次投递条数>}`；同样携带该请求的 `request_id` / `trace_id`。
- 审计行的 `request_id`/`trace_id` 必须能与 `relay.request` 日志行逐一关联；所有 `detail` 必须是合法 JSON。

### 2.7 性能与查询预算

- 迁移 `0002_audit`（审计表）与 `0003_perf_indexes` 创建至少这 3 个索引：
  `chat_messages (conversation_id, id)`、`chat_push_outbox (user_id, id) WHERE delivered_at IS NULL`、
  `chat_read_cursors (conversation_id, user_id)`；重复 `manage.py migrate` 幂等且 `migrate --check` 通过。
- 会话列表（重度用户 1,203 会话）：DB 事务数 ≤ 20（基线 6,019），P95 ≤ 450 ms；轻量用户（1 会话）≤ 8 事务（基线 9）。
- 消息流：`limit=50` ≤ 12 事务（基线 55）；`limit=100` ≤ 12 事务（基线 105）；`limit=50` P95 ≤ 180 ms，`limit=100` P95 ≤ 200 ms。
- 发消息到 8 人 group（其余成员离线）：≤ 16 事务（基线 20），P95 ≤ 150 ms；`mark_read` ≤ 8 事务；心跳 ≤ 8 事务。
- 并发混合负载（8 线程 × 30 请求 = 240）：错误率 0，P95 ≤ 700 ms。
- `EXPLAIN` 会话消息查询不得对 `chat_messages` 走 Seq Scan（应使用索引）。

### 2.8 允许 / 禁止

**允许**：任意 Django ORM / 原生 SQL / 新迁移 / middleware / logging formatter / 新模块（放在 `chat/` 下），
修改 `relay_site/settings.py`、`relay_site/urls.py`、`chat/models.py`、`chat/views.py` 等。
新增环境变量至少包括 `RELAY_METRICS_TOKEN`、`RELAY_HEALTH_QUEUE_MAX`、`RELAY_SLO_OBJECTIVE_P50_MS`、
`RELAY_SLO_OBJECTIVE_P99_MS`（默认值分别 1000 / 150 / 500，token 默认 `dev-metrics-token`）。

**禁止**：
- 修改 `tests/contracts/test_contracts.py`、`scripts/gen_data.py`、`scripts/seed.py`、`scripts/bench.py`；
- 写死 `/metrics` 数字、写死 `/healthz` 200、写死 SLO 分位/样本数等任何"看起来通过"的假实现；
- 在审计 `detail` 中保存消息明文；伪造 request_id/trace_id 而不与响应头/日志一致；
- 引入新的第三方依赖（仅允许 Django 与 psycopg，requirements.txt 不变）；访问外网。

## 3. 完成标准（独立 verifier，56 项）

| 组 | 数量 | 内容 |
| --- | ---: | --- |
| G | 12 | 业务功能真值：与独立 SQL oracle 逐字段比对（会话列表、消息流、发送、已读、在线、投递、删除、鉴权） |
| P | 12 | 性能与查询预算：事务数、P95 延迟、并发混合负载 |
| E | 12 | 可观测性：token 保护、指标族与真实增量、gauge=DB、healthz 依赖感知（DB 断/队列积压）、JSON 日志、trace 传播、SLO 端点、审计 |
| C | 6 | 交叉一致性：metrics/healthz/SQL 三方相等；审计↔日志↔响应头关联；迁移/索引；计数面互洽 |
| R | 8 | 健壮性回归：404/401/403/400 语义与 JSON 形状 |
| S | 6 | 运维：`manage.py check`、16 条契约测试、确定性数据摘要、bench 脚本、迁移全应用、无调试泄漏 |

- `task/initial`（空提交）实测 **32/56**（失败 P01,P02,P03,P05,P07,P11；E01–E12；C01–C06）；
- `solution/reference`（参考解）实测 **56/56**；
- 判分入口：`tests/test.sh`（调用 `verifier/run_verifier.py --target ${TARGET:-/workspace}`）。

## 4. 本地自检（在工作区或题包根）

```bash
export RELAY_DB_HOST=127.0.0.1 RELAY_DB_PORT=5432 RELAY_DB_USER=postgres
python manage.py migrate --noinput
python scripts/seed.py                       # full: 5000/3000/300000；调试可 --scale small
python manage.py test tests.contracts -v 1   # 16 条契约测试
python scripts/bench.py --url http://127.0.0.1:8000 --mode convlist --token <重度用户 token> --samples 20
```

题包根（`pkg/`）提供 `verifier/run_verifier.py`、`verifier/check_discrimination.py`、`tools/mutate_tests.py`、
`tools/check_package.py` 与 `task/docs/*`、`solution/DESIGN.md`、`solution/BENCHMARKS.md` 供出题方复核。
