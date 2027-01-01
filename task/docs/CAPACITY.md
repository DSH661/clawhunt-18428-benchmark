# CAPACITY — 容量、索引与健康阈值（#18428 Relay）

## 1. 数据规模与存储估算（full seed）

| 表 | 行数 | 主要列 | 参考解索引 |
| --- | ---: | --- | --- |
| `chat_users` | 5,000 | name, handle(unique), api_token(unique) | 默认 PK/unique |
| `chat_conversations` | 3,000 | kind, title, owner_user_id | 默认 FK |
| `chat_members` | 12,338 | conversation_id, user_id（唯一约束） | `uniq_member_conv_user` |
| `chat_messages` | 300,000 | conversation_id, sender_id, content, created_at, deleted_at | `ix_chat_messages_conv_id (conversation_id, id)` |
| `chat_read_cursors` | 2,869 | conversation_id, user_id, last_read_message_id | `ix_chat_readcursor_conv_user (conversation_id, user_id)` |
| `chat_presence` | 5,000 | user_id(PK), last_heartbeat_at | 默认 PK |
| `chat_push_outbox` | 120（+运行期） | user_id, message_id, trace_context, delivered_at | `ix_chat_push_undelivered (user_id, id) WHERE delivered_at IS NULL` |
| `chat_audit` | 运行期增长 | actor, action, object_type, object_id, detail, request_id, trace_id | 默认 PK（按需可加 `(action, object_id)`） |

- `chat_messages` 约 300k 行、每行 `content` 为 24 条语料之一（平均 ~45 字节），表+索引在本机约 60–90 MB，
  `ANALYZE` 在 seed 结束时执行（8 张表全部 ANALYZE）。全量 seed（COPY）实测约 3.1–4.3 s。
- 增长率假设：若日消息 10 万条（约 3 天 full 数据），300k→3M 行时：
  - 会话消息流仍走 `(conversation_id, id)` 复合索引（每会话 45–200 条，索引扫描代价恒定）；
  - 未投递推送走部分索引 `WHERE delivered_at IS NULL`，索引大小只与积压量成正比（与历史已投递量无关）；
  - 会话列表的 last_message/unread 走 LATERAL 或相关子查询 + 上述索引，重度用户 1,203 会话仍为单条 SQL。

## 2. 查询预算（verifier P 组，full 数据）

| 项 | 预算 | 参考解实测 | 基线实测 |
| --- | ---: | ---: | ---: |
| 重度用户会话列表 DB 事务 | ≤ 20 | 4 | 6019 |
| 重度用户会话列表 P95 | ≤ 450 ms | ~203–255 ms | ~2702 ms |
| 轻量用户会话列表 DB 事务 | ≤ 8 | 4 | 9 |
| feed limit=50 DB 事务 | ≤ 12 | 5 | 55 |
| feed limit=100 DB 事务 | ≤ 12 | 5 | 95 |
| feed limit=50 / 100 P95 | ≤ 180 / 200 ms | ~63 ms | 85 / 99 ms |
| 8 人 group 发消息 DB 事务 | ≤ 16 | 15 | 20 |
| 发消息 P95 | ≤ 150 ms | ~64–75 ms | 69–74 ms |
| mark_read / presence DB 事务 | ≤ 8 / ≤ 8 | 6 / 5 | 6 / 5 |
| 并发混合负载 8×30 | 错误 0，P95 ≤ 700 ms | 0 错误，~250 ms | 0 错误，~239 ms |

> 事务数口径：`pg_stat_database.xact_commit` 在单个请求前后的差值（autocommit 下每条 SQL 一个事务）。
> verifier 的 P04/P06/P08/P10/P12 是回归护栏（基线本来就过）；P01/P02/P03/P05/P07/P11 是基线设计内失败项。

## 3. 连接与并发

- 默认 `CONN_MAX_AGE=0`：每个请求新建 PG 连接（本机 35–45 ms），是 60 ms 延迟地板的主因；保持该默认即可
  满足全部预算，若追求更低延迟可在生产改为 `CONN_MAX_AGE=30` 并配套 `CONN_HEALTH_CHECKS=True`（本题不要求）。
- Django `runserver` 为多线程开发服务器；并发测试 8 线程 × 30 请求（240 请求）全部 200，P95 ~250 ms。
- `/healthz` 每次请求执行 2 条只读 SQL（`SELECT 1` + 未投递计数），P95 ~67 ms；适合作为 liveness/readiness 探针
  （若接入负载均衡，建议探针间隔 ≥5 s）。

## 4. 健康阈值与告警口径

- 队列积压：`RELAY_HEALTH_QUEUE_MAX` 默认 **1000**（未投递 `chat_push_outbox` 行数）。
  基线未投递 120 行；`/healthz` 在深度 ≥1000 时返回 `503 degraded`（verifier 真实插入 1000 行验证并在清理后验证恢复 200）。
- 数据库不可用：`SELECT 1` 异常 → `503 degraded`、`db="error"`、`checks.db.ok=false`（verifier 用坏端口实例验证）。
- SLO 目标：`p50_ms ≤ 150`、`p99_ms ≤ 500`（`RELAY_SLO_OBJECTIVE_P50_MS` / `RELAY_SLO_OBJECTIVE_P99_MS`），
  `slo_met = p50 <= 150 and p99 <= 500`；只统计业务路由（排除 `/metrics`、`/healthz`、`/api/v1/internal/*`）。
- 指标基数控制：`relay_requests_total{method,status}` 只有 4 种方法 × 常见状态码；`relay_messages_sent_total{channel}`
  只有 `dm`/`group` 两个值；直方图 11 个桶 + `+Inf`；无用户/会话 id 标签，避免高基数。

## 5. 数据库维护

- seed 后执行 `ANALYZE`（8 张表），保证 `EXPLAIN` 走索引（verifier C05 检查 `chat_messages` 查询无 Seq Scan）。
- 建议生产对 `chat_push_outbox` 已投递行按 `delivered_at` 做周期性清理/归档，并保留部分索引只覆盖未投递行。
- `chat_audit` 只追加；`detail` 仅存摘要（`content_sha256_16`）不存消息明文，降低敏感数据留存面。
