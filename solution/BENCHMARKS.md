# BENCHMARKS — 实测基线、参考解与判别/变异结果（#18428 Relay）

全部数字来自本机真实运行：Windows 11 原生、PostgreSQL 16.10（127.0.0.1:54330）、Python 3.12、
Django 5.2.20、psycopg 3.3.11、full 数据（5000 用户 / 3000 会话 / 12338 成员 / 300000 消息）。
事务数口径：`pg_stat_database.xact_commit` 单请求前后差值（autocommit，每 SQL 一事务）。

## 1. 基线与参考解对比（calib 实测，中位数）

| 操作 | 基线 P50 / P95 (ms) | 基线事务 | 参考解 P50 / P95 (ms) | 参考解事务 |
| --- | ---: | ---: | ---: | ---: |
| 会话列表·重度用户 id=2（1203 会话） | 2469.5 / 2701.7 | 6019 | 184.9 / 203.7 | 4 |
| 会话列表·普通用户 | 63.4 / 77.8 | 14 | 60.7 / 65.2 | 4 |
| 消息流 limit=50 | 75.8 / 84.8 | 55 | 60.7 / 62.9 | 5 |
| 消息流 limit=100 | 84.6 / 98.5 | 95 | 60.7 / 62.9 | 5 |
| 发消息（dm） | 59.7 / 74.2 | 8 | 60.4 / 64.9 | 9 |
| mark_read | 60.9 / 62.7 | 6 | 61.1 / 64.2 | 6 |
| push_deliver | 59.7 / 63.1 | 4 | 61.2 / 157.2 | 4 |
| presence beat | 58.3 / 61.8 | 5 | 61.4 / 63.2 | 5 |
| `/healthz` | 14.9 / 15.7 | 0 | 61.7 / 67.0 | 4 |
| 全量 seed (`scripts/seed.py`) | 3.1 s | — | 3.3 s | — |

## 2. 独立 verifier 判分

| 目标 | 结果 | 失败项 | 耗时 |
| --- | --- | --- | ---: |
| `solution/reference` | **56/56 PASS** | — | 见 `verifier/report.json`（elapsed_seconds） |
| `task/initial`（空提交） | **32/56 FAIL** | 24 项：P01,P02,P03,P05,P07,P11；E01–E12；C01–C06 | 见 `verifier/starter-report.json` |
| S8-no-perf（partial：去索引 + N+1） | FAIL | 见 `verifier/discrimination-report.json` | — |

reference 报告 `verifier/report.json` 的 P 组证据示例：
- P01 `xact_med=4`（预算 ≤20）；P02 P50 199.6 / P95 206.3 ms（预算 ≤450 ms）；
- P03 `xact_med=5`（≤12）；P04 P95 67.7 ms；P05 `xact_med=15`（≤16）；P06 P95 62.8 ms；P07 `xact_med=4`（≤8）；P08 P95 59.4 ms；P11 `xact_med=5`（≤12）；
- P09 并发 8×30=240 请求错误 0（6.6 s）；P10 P50 216.0 / P95 254.3 ms（≤700 ms）；P12 mark_read 6 / presence 5。
- reference 全量判分 elapsed 28.6 s（seed 4.0 s）；initial elapsed 66.6 s（seed 4.0 s），starter P02 P50 2789.7 / P95 2873.5 ms。

## 3. 判别变体（`verifier/discrimination-report.json`，full 规模）

- **ALT-raw-sql**：第二套正确实现（LATERAL 原生 SQL 会话列表 / JOIN 原生 SQL 消息流 / 原生 SQL healthz），
  期望 **PASS 56/56**（`expected_overall=PASS`）。
- **S1–S8** 偷懒变体均期望 **FAIL** 且命中 must_fail：
  - S1 `/metrics` 去掉 token 校验 → E01；
  - S2 gauges 写死 0 → E04/C01/C02；
  - S3 静态 `/healthz` → E05/E06/E07；
  - S4 忽略客户端 X-Trace-Id → E08/E09/E12/C03；
  - S5 outbox trace_id 留空 → E10；
  - S6 删除消息不写审计 → E12/C03/C04；
  - S7 静态 SLO → E11/C06；
  - S8 去掉 0003 索引 + 恢复 N+1 → P01/P03/P07/P11/C05。

## 4. 变异测试（`verifier/mutation-report.json`，小规模快速判分 `RELAY_VERIFY_SCALE=small`）

12 个单点逻辑/契约变异体（M01–M12）：忽略 trace、去掉 metrics token 校验、写死 gauges、
忽略队列阈值、DB 异常标 ok、JSON 日志丢上下文、outbox trace 留空、删除/投递审计缺失、
SLO 样本写死、feed 恢复 N+1。期望 `killed=12 alive=0`。

## 5. 三档试做（`trial/trial.json`）

- empty = `task/initial`（32/56 FAIL）
- partial = `S8-no-perf`（保留可观测性但去索引+恢复 N+1，FAIL）
- full = `solution/reference`（56/56 PASS）
- 真实独立模型试做（`trial/model-trial/`）：沙箱只给题面+initial，模型 6 增 4 改，官方 verifier **56/56 PASS**（29.8 s；P02 P95 104.6 ms，P05 7 事务）

## 6. 结论

基线到参考解：重度用户会话列表事务数下降约 1500×（6019→4），P50 延迟下降约 13×（2469.5→184.9 ms）；
feed 事务 55→5 / 95→5；可观测性 12 项与交叉一致性 6 项从 0 到全过；判别与变异测试证明判分不可被
写死指标、静态健康页、空 trace、缺审计、静态 SLO 或无索引 N+1 蒙混。
