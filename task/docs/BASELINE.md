# BASELINE — initial 基线实测（#18428 Relay）

所有数字均为本机真实运行结果：Windows 11 + PostgreSQL 16.10（127.0.0.1:54330，user=postgres）+
Python 3.12 / Django 5.2.20 / psycopg 3.3.11，`scripts/seed.py`（full：5000 用户 / 3000 会话 /
12338 成员 / 300000 消息 / 2869 已读游标 / 5000 心跳 / 120 未投递推送）。

## 1. 复现命令

```powershell
$env:PYTHONUTF8="1"; $env:RELAY_DB_PORT="54330"; $env:RELAY_DB_NAME="relay_dev"
python -X utf8 manage.py migrate --noinput     # initial: 仅 0001_initial
python -X utf8 scripts/seed.py                 # full，约 3.3 s（COPY）
python -X utf8 manage.py test tests.contracts  # 16 tests OK（约 0.2 s）
```

- full seed 输出：`seed: OK scale=full users=5000 conversations=3000 members=12338 messages=300000 secs=3.1 sample_sha=fb0132a50410`
- 确定性样本摘要（前 200 条消息内容 SHA256）：`sample_sha=fb0132a50410...`（`scripts/gen_data.py` 固定 seed=18428）
- 16 条契约测试在 initial 与 reference 均 `Ran 16 tests ... OK`。

## 2. 基线性能（initial，原生 PG，full 数据，20 次以内采样；事务数来自 `pg_stat_database.xact_commit` 差值）

| 操作 | P50 (ms) | P95 (ms) | DB 事务/请求（中位） | 说明 |
| --- | ---: | ---: | ---: | --- |
| 会话列表·重度用户 id=2（1,203 会话） | 2469.5 | 2701.7（verifier 实测 P95 2873.5） | **6019** | 每会话 5 次查询：成员行→conversation→last_message→read cursor→unread count→members |
| 会话列表·普通用户 id=1（2 会话） | 63.4 | 77.8 | **14** | 每会话 5 次 + 基础 4 |
| 消息流 limit=50（conv 3） | 75.8 | 84.8 | **55** | 逐条 `User.objects.get(pk=m.sender_id)` |
| 消息流 limit=100（conv 3） | 84.6 | 98.5 | **95** | 同上 |
| 发消息（dm，1 个离线成员） | 59.7 | 74.2 | 8 | 循环内逐成员 `Presence.objects.filter(...).first()` |
| 发消息（8 人 group，7 个离线成员） | 60.0 | 69.0 | **20** | 逐成员 presence 查询 + 逐条 push insert |
| mark_read | 60.9 | 62.7 | 6 | |
| push_deliver（limit 20） | 59.7 | 63.1 | 4 | |
| presence beat | 58.3 | 61.8 | 5 | |
| `/healthz` | 14.9 | 15.7 | **0** | 写死 200，不访问数据库 |

> 连接开销：settings 默认 `CONN_MAX_AGE=0`，每个请求新建 PG 连接（本机约 35–45 ms），因此简单请求
> P50 约 58–62 ms；`/healthz` 因不碰 DB 仅约 15 ms。

## 3. 基线可观测性缺口（verifier 实测 `verifier/starter-report.json` = 32/56）

| 设计内失败（24 项） | 现象 |
| --- | --- |
| P01, P02, P03, P05, P07, P11 | 会话列表 6019 事务/2.47 s；消息流 55/95 事务；8 人 group 发消息 20 事务；轻量会话列表 9 事务（>8） |
| E01–E12 | 无 `/metrics`（404）、无 JSON 日志、无 X-Request-Id/X-Trace-Id 头、`/healthz` 仅 `{"status":"ok"}`、无 SLO 端点（404）、无 `chat_audit` 表、outbox 未携带中间件 trace_id |
| C01–C06 | 指标/healthz/SQL 无法三方一致（无指标）；无审计关联；缺 3 个性能索引且 EXPLAIN 为 Seq Scan；计数面不存在 |

初始通过的 32 项：G01–G12（业务功能与 oracle 完全一致：会话列表/消息流/发送/已读/在线/投递/删除/鉴权）、
P04/P06/P08/P09/P10/P12（延迟与并发回归项）、R01–R08（健壮性）、S01–S06（运维静态）。

## 4. 参考解对照（同机同数据，`solution/reference`）

| 操作 | P50 (ms) | P95 (ms) | DB 事务/请求 | 变化 |
| --- | ---: | ---: | ---: | --- |
| 会话列表·重度用户 id=2 | 184.9 | 203.7 | 4 | 事务 6019→4；P50 2469.5→184.9 ms |
| 会话列表·普通用户 | 60.7 | 65.2 | 4 | 事务 14→4 |
| 消息流 limit=50 | 60.7 | 62.9 | 5 | 事务 55→5 |
| 消息流 limit=100 | 60.7 | 62.9 | 5 | 事务 95→5 |
| 发消息（8 人 group） | 60–62 | 63.6 | 15 | 事务 20→15 |
| mark_read / presence | 61.1 / 61.4 | 64.2 / 63.2 | 6 / 5 | 不变 |
| `/healthz` | 61.7 | 67.0 | 4 | 依赖感知：`SELECT 1` + 队列计数 |

参考解 verifier 结果：**56/56 PASS**（`verifier/report.json`）；initial **32/56 FAIL**（`verifier/starter-report.json`）；
9 个判别变体 ALT PASS + S1–S8 FAIL（`verifier/discrimination-report.json`）；12 个变异体 12/12 killed
（`verifier/mutation-report.json`）。
