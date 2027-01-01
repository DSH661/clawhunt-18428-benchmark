# Harbor 任务指令（#18428 Relay 即时通讯可观测性建设）

你的工作区（默认 `/workspace`）是即时通讯服务 **Relay** 的 **initial 基线**（Django 5.2 + psycopg 3 +
PostgreSQL 16，业务功能完整、16 条契约测试全绿，但可观测性为零且存在真实的 N+1/缺索引性能缺陷）。

目标：在**不破坏既有 HTTP API 契约与 16 条契约测试**的前提下，完成可观测性建设与性能修复，
使独立黑盒 verifier 的 56 项检查全部通过（目标 56/56）：

1. 阅读 `TASK.md`、`docs/BASELINE.md`、`docs/CAPACITY.md`、`docs/repro.md`，理解 9 个业务端点、
   数据规模（5000 用户 / 3000 会话 / 12338 成员 / 300000 消息 / 2869 已读游标 / 5000 心跳 / 120 推送队列）、
   指标/日志/trace/健康/SLO/审计契约与查询预算。
2. 复现基线：`manage.py migrate` → `scripts/seed.py`（默认 full，约 3–4 秒）→ `manage.py test tests.contracts`
   → `scripts/bench.py`。观察重度用户 id=2 的会话列表一次请求约 2.5 秒 / 6019 个 DB 事务。
3. 完成改造（允许任意 ORM / 原生 SQL / 新迁移 / middleware / logging formatter / `chat/` 新模块）：
   - token 保护的 `GET /metrics`（`X-Metrics-Token` == `RELAY_METRICS_TOKEN`，7 个公开指标族，gauge 实时来自 DB，
     内部 SLO 直方图不外露）；
   - 单行 JSON 结构化日志（`relay.request` 含 request_id/trace_id/method/path/status/duration_ms）；
   - 每个响应带 `X-Request-Id`（uuid4）与 `X-Trace-Id`（回显客户端或等于 request id），trace 贯穿
     日志 → `chat_push_outbox.trace_context` → `push/deliver` 载荷；
   - 依赖感知 `GET /healthz`（`SELECT 1` + 未投递队列计数；队列 ≥ `RELAY_HEALTH_QUEUE_MAX`(1000) 或 DB 不可用 → 503）；
   - `GET /api/v1/internal/slo`（samples/p50/p95/p99/objective/slo_met/generated_at，只统计业务路由）；
   - 迁移 `0002_audit` 建 `chat_audit` 并在删除消息/推送投递时写审计（禁止存消息明文）；
   - 迁移 `0003_perf_indexes` 建 3 个索引，消除会话列表与消息流的 N+1（预算见 TASK.md §2.7）。
4. 自检命令（在题包根或按 Harbor 入口）：
   - `python verifier/run_verifier.py --target <workspace> --out verifier/report.json`（56/56 PASS）
   - `python verifier/run_verifier.py --target task/initial --out verifier/starter-report.json`（FAIL，预期 32/56）
   - `python verifier/check_discrimination.py`（ALT PASS；S1–S8 FAIL 命中 must_fail）
   - `python tools/mutate_tests.py`（12 变异体 killed）
   - `python tools/check_package.py --no-write`（4/4 parts present + manifest ok）

约束：离线环境、无外部服务/凭证；**禁止**修改 `tests/contracts/test_contracts.py`、`scripts/gen_data.py`、
`scripts/seed.py`、`scripts/bench.py`；禁止写死指标/健康/SLO 数字或伪造 trace/审计；不引入新第三方依赖。
PostgreSQL 16 原生实例通过 `RELAY_DB_HOST/PORT/USER/PASSWORD/NAME` 配置（默认 127.0.0.1:54330）。
Verdict 以 `tests/test.sh`（调用 `verifier/run_verifier.py --target ${TARGET:-/workspace}`）为准。
