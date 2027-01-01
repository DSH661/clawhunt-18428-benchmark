# 模型试做最终总结（subagent ses_d2ded9e88ffeS4LwEC6AheG0Jr 返回）

已完成改造，所有改动仅位于 `workspace\` 内，未修改禁改文件，也未新增第三方依赖。

## 改动/新增文件
- **新增** `chat/obs.py`：JSON 日志 formatter、请求/追踪中间件、线程安全指标注册表、Prometheus 文本导出、内部 SLO 采样、审计写入与 `relay.audit` 日志。
- **修改** `chat/views.py`：
  - 新增 `GET /metrics`（`X-Metrics-Token` 保护，7 个公开指标族，gauge 每次抓取实时查 DB，不暴露内部 SLO 直方图）；
  - 新增 `GET /api/v1/internal/slo`；
  - `/healthz` 改为真实 `SELECT 1` + 队列深度探测（DB 异常或队列 ≥ 阈值 → 503 degraded）；
  - 会话列表改为单条 LATERAL/子查询 SQL（消除 N+1）；
  - 消息流改为 join 发送者单查询；
  - 发消息离线成员单查询 + `bulk_create`，outbox `trace_context` 写入真实 trace_id；
  - 删除消息、推送投递写 `chat_audit` 并输出 `relay.audit` 日志，删除审计只存 `content_sha256_16`；
  - 发消息/心跳/推送投递计数器接入真实业务路径。
- **修改** `chat/models.py`：新增 `ChatAudit` 模型；为消息、推送 outbox（部分索引）、已读游标添加 3 个索引定义。
- **新增** `chat/migrations/0002_audit.py`、`chat/migrations/0003_perf_indexes.py`。
- **修改** `relay_site/settings.py`：注册中间件，配置单行 JSON 日志输出。
- **修改** `relay_site/urls.py`：注册 `/metrics` 与 `/api/v1/internal/slo`。
- **新增** `chat/management/commands/runserver.py`：数据库不可达时跳过启动期迁移检查，保证坏库实例能启动并由 `/healthz` 返回 503。

## 关键设计
- 中间件统一生成 uuid4 `request_id`，回显或回退 `trace_id`，所有响应（含 401/403/404/503）都带 `X-Request-Id` / `X-Trace-Id`；日志、审计、outbox trace 链路共用同一组 id。
- 指标计数器进程内加锁维护，直方图 11 桶 + `+Inf`；gauge 抓取时执行 TASK 指定的原始 SQL。
- SLO 仅记录业务路由（排除 `/metrics`、`/healthz`、`/api/v1/internal/*` 及未知路由），按 3600s 窗口计算分位并保证单调。
- 性能修复依赖 `(conversation_id,id)`、部分索引 `(user_id,id) WHERE delivered_at IS NULL`、`(conversation_id,user_id)`。

## 自测结果
- `manage.py check` 通过；`migrate` 成功应用 0001/0002/0003，重复 `migrate` 无操作，`migrate --check` 退出码 0。
- `manage.py test tests.contracts`：16 tests OK。
- full seed（`sample_sha=fb0132a50410`）后手工验证：
  - `/healthz`：正常 200；模拟队列 1120 → 503 degraded；清理后恢复 200；坏端口实例 → 503 `db=error` 且响应头齐全。
  - `/metrics`：错误/缺失 token 401 纯文本，正确 token 200 且 Content-Type 含 `text/plain; version=0.0.4`；7 个指标族、HELP/TYPE 齐全；gauge 与独立 SQL 一致；无内部直方图泄漏。
  - 性能：重度用户会话列表 6 事务（≤20）、bench P95 ≈156ms（≤450ms）；轻量用户 6 事务（≤8）；消息流 limit=50/100 均 7 事务（≤12）、耗时 ≈50/69ms；8 人 group 发消息 9 事务（≤16）；mark_read 5、presence 7（均 ≤8）；并发 8×30 错误 0、P95 ≈233ms（≤700ms）；EXPLAIN 中 `chat_messages` 走 Index Scan。
  - 审计/trace：删除与投递审计行字段、JSON detail、request_id/trace_id 与响应头及 `relay.request`/`relay.audit` JSON 日志一致；outbox `trace_context` 原样透传到 `push/deliver`。
  - SLO 端点字段完整，samples 随业务请求增长，分位单调。

## 未完成项
- 无功能项遗留。说明：基线 0001 迁移的显式 `id` 定义与隐式 AutoField 存在既有 `makemigrations --check` 漂移警告（初始基线即存在，不影响 `migrate`/契约测试），未改动 0001。
