# DESIGN — Relay 可观测性参考解设计说明（#18428）

参考解位于 `solution/reference/`，相对 `task/initial` 的补丁为 `solution/reference-solution.patch`
（在 initial 副本上 `git apply` 后与 reference 逐字节一致，31 个文件）。

## 1. 根因与改动总览

| 缺口 | initial 根因 | 参考解改动 |
| --- | --- | --- |
| 无指标 | 无指标注册表、无 `/metrics` 路由 | `chat/observability.py`（进程内 Counter/Histogram/GaugeFunc + Prometheus 文本渲染）+ `chat/views_obs.py::metrics` |
| 日志不可解析 | Django 默认文本 formatter | `chat/logfmt.py::JsonFormatter` + `relay_site/settings.py` LOGGING（`relay`/`relay.request`/`relay.audit` → JSON console） |
| 无 request/trace id | 无中间件 | `chat/middleware.py::RelayContextMiddleware`：uuid4 request_id、透传/回显 X-Trace-Id、请求计数与 SLO 直方图、`relay.request` 日志 |
| `/healthz` 写死 | 直接 `return JsonResponse({"status":"ok"})` | `chat/views.py::healthz`：`SELECT 1` + 未投递队列计数，队列 ≥ `RELAY_HEALTH_QUEUE_MAX`(1000) 或 DB 异常 → 503 degraded |
| 无 SLO | 无统计 | `chat/views_obs.py::slo`：读取 `app_duration_seconds` 直方图，输出 p50/p95/p99/目标/slo_met/generated_at |
| 无审计 | 无表无写入 | `chat/models.py::AuditEvent` + 迁移 `0002_audit`；`chat/audit.py::write_audit` 在删除消息 / 推送投递时写 `chat_audit` 并输出 `relay.audit` JSON 日志 |
| 会话列表 N+1 | 每会话 5 次查询（共 6019 事务） | `views.py::conversations_list`：`select_related("conversation")` + 4 个相关子查询注解 + `Count("conversation__members", distinct=True)` 单条 SQL |
| 消息流 N+1 | 逐条 `User.objects.get` | `views.py::feed_messages`：`select_related("sender")` |
| 发消息逐成员查 presence | 循环内 `Presence.objects.filter` + 逐条 insert | 先一次 `Presence.objects.filter(user_id__in=...)` 建 dict，再按离线成员插入 |
| 缺索引 | 仅默认 FK/唯一索引 | 迁移 `0003_perf_indexes`：`ix_chat_messages_conv_id (conversation_id, id)`、`ix_chat_push_undelivered (user_id, id) WHERE delivered_at IS NULL`、`ix_chat_readcursor_conv_user (conversation_id, user_id)` |

## 2. 指标契约（`chat/observability.py`）

- 注册 7 个公开指标族（全部带 HELP/TYPE，`relay_` 前缀，无高基数标签）：
  `relay_requests_total{method,status}`、`relay_messages_sent_total{channel}`、
  `relay_push_delivered_total`、`relay_heartbeats_total`、`relay_request_duration_seconds`（11 桶 +Inf）、
  `relay_push_queue_depth`（GaugeFunc：每次渲染执行 `SELECT count(*) ... WHERE delivered_at IS NULL`）、
  `relay_online_users`（GaugeFunc：`last_heartbeat_at > now() - interval '60 seconds'`）。
- 第 8 个指标族 `relay_app_request_duration_seconds_internal` 仅供 SLO 端点使用，**不导出**到 `/metrics`
  （`EXPOSED_FAMILIES` 过滤掉名称含 `internal` 的族）。
- `Counter` 支持无标签（`labels=()`）；`Histogram` 保存 count/sum/bucket 与最近 10000 个原始样本用于分位。
- 线程安全：全局 `_LOCK` 保护 Counter/Histogram 更新（runserver 多线程下不丢计数）。

## 3. 请求链路（middleware → 日志/指标 → 审计/outbox）

1. `RelayContextMiddleware` 为每个请求生成 `request_id = uuid4()`，`trace_id = X-Trace-Id` 头或 `request_id`，
   存入 thread-local（`middleware.get_request_id()/get_trace_id()`）。
2. 视图返回后：`requests_total.inc`、`request_duration_seconds.observe`；非 `/metrics`、`/healthz`、
   `/api/v1/internal/*` 的请求再计入 `app_duration_seconds`（SLO 口径）。
3. 响应头写回 `X-Request-Id` / `X-Trace-Id`；输出 `relay.request` JSON 日志（同一对 id）。
4. `send_message` 为离线成员写 `PushOutbox.trace_context = {"trace_id": get_trace_id(), "span": "send_message"}`；
   `push_deliver` 原样返回 `trace_context`。未显式给 `X-Trace-Id` 时 trace_id 即 request_id，从而
   请求→日志→队列→投递全链路可关联。
5. 敏感动作经 `audit.write_audit` 写入 `chat_audit`（携带 request_id/trace_id）并输出 `relay.audit` 日志；
   删除消息的 `detail` 只存 `content_sha256_16`，不存原文。

## 4. 健康检查与 SLO

- `/healthz`：`SELECT 1` 记录 `latency_ms`；再查未投递队列深度；`queue_ok = db_ok and depth is not None and depth < max(1000)`；
  `ok = db_ok and queue_ok` → 200/503；响应体含 `status/db/queue_depth/checks.db/checks.queue`。
  数据库异常被捕获，返回 `db="error"`、`checks.db.ok=false`、503。
- `/api/v1/internal/slo`：`samples = hist.count`，`p50/p95/p99` 由 `Histogram.quantiles` 取分位（空样本为 0）；
  `slo_met = p50 <= 150 and p99 <= 500`；`generated_at` 为 UTC ISO `...Z`。

## 5. 迁移与性能

- `0002_audit.py`：建 `chat_audit`（9 列）；`0003_perf_indexes.py`：3 个索引（含一个部分索引，RunSQL 带 reverse_sql）。
- `conversations_list` 的 unread 子查询用 `Coalesce(Subquery(cursor), 0)`，兼容没有已读游标的会话；
  外层 `Count("conversation__members", distinct=True)` 统计全部成员数；一条 SQL 返回全部 1203 个会话。
- `feed_messages` 用 `select_related("sender")` 一次 JOIN 取回 sender_name；空页（limit=0）不取 `page[-1]`。
- 实测（full，原生 PG 16.10）：重度会话列表事务 6019→4、P50 2469.5→184.9 ms；feed50 事务 55→5；
  feed100 事务 95→5；8 人 group 发消息事务 20→15；全部 56 项 verifier 检查通过。

## 6. 与 verifier 的关系

独立 verifier（`verifier/run_verifier.py` + `oracle.py`）不 import 目标代码：复制目标到临时目录、建一次性库
`relay_v_<pid>_<rand>`、执行目标自己的 `migrate`/`seed.py`/`runserver`，只通过 HTTP、独立 psycopg 连接、
系统目录/EXPLAIN 与进程 stdout 日志判分。期望值由 `oracle.py` 用独立集合式 SQL 复算；夹具（重度/轻量/无会话用户、
主会话、DM/group 会话）从真实数据动态选取，不硬编码 id。E06 通过 `wsgiref` 在坏 DB 端口上启动目标 WSGI 应用验证
`/healthz` 503；E07 真实插入 1000 行积压验证阈值并在清理后验证恢复。

## 7. 复现

见 `task/docs/repro.md`：`manage.py migrate → scripts/seed.py → verifier/run_verifier.py`。
题包自检：`tools/check_package.py --no-write`（4/4 parts present + manifest ok）。
