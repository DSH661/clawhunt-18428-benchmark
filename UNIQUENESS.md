# 不重复性声明（UNIQUENESS）

- 本题为 ClawHunt **#18428**（`[客户代发] B4 可观测性建设·即时通讯·困难·#09415`）专属题包，
  与其他 B4 题（如 EMR 性能容量、其他业务域的可观测性题）在业务域模型、schema、指标契约、检查项与变体上均不同。
- 专属要素：
  - 即时通讯域模型：`chat_users / chat_conversations / chat_members / chat_messages / chat_read_cursors / chat_presence / chat_push_outbox / chat_audit`；
  - 固定种子 `18428` 合成数据：5,000 用户 / 3,000 会话 / 12,338 成员 / 300,000 消息 / 2,869 已读游标 / 5,000 心跳 / 120 未投递推送；重度用户 id=2 在 1,203 个会话；
  - 9 个 HTTP 业务端点 + 2 个可观测性端点（`/metrics`、`/api/v1/internal/slo`）与精确 JSON 契约；
  - 专属 Prometheus 指标族（`relay_requests_total{method,status}`、`relay_messages_sent_total{channel}`、`relay_push_delivered_total`、
    `relay_heartbeats_total`、`relay_request_duration_seconds`、`relay_push_queue_depth`、`relay_online_users`，内部 SLO 直方图不外露）；
  - 全链路 request_id/trace_id 传播（HTTP 头 → JSON 日志 → `chat_push_outbox.trace_context` → deliver 载荷 → `chat_audit`）；
  - 依赖感知 `/healthz`（`SELECT 1` + 队列阈值 `RELAY_HEALTH_QUEUE_MAX=1000`，DB 断/积压 503）；
  - 56 项检查（G/P/E/C/R/S 六组）与阈值（重度会话列表事务 ≤20 / P95 ≤450 ms、feed50/100 事务 ≤12、
    8 人 group 发消息事务 ≤16、并发 8×30 P95 ≤700 ms）；
  - 8 个偷懒变体（S1 无 token 保护、S2 写死 gauges、S3 静态 healthz、S4 忽略客户端 trace、S5 outbox trace 留空、
    S6 删除不写审计、S7 静态 SLO、S8 去索引+N+1）与 ALT（原生 SQL LATERAL 第二实现）；
  - 12 个单点逻辑变异体 M01–M12。
- 参考解（Django ORM + 中间件 + 自研指标注册表 + 迁移 0002/0003）与 ALT（原生 SQL 视图路径）均独立于其他订单的实现；
  无真实用户/聊天数据；无外部素材；不复制任何其他题包的代码或数据。
