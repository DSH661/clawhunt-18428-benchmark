# 验收 Rubric（#18428 Relay 即时通讯可观测性建设）— 32 条是/否

判定规则：每条只判 **是/否**；32 条全部为"是"才验收通过。完整机器可读版见 `rubric.json`
（字段：id / category / criterion / method / evidence）。

## 视觉（4 条）

| ID | 判定标准（是/否） | 判定方法 | 证据 |
| --- | --- | --- | --- |
| R01 | 目录结构清晰（task/solution/verifier/tools/logs/milestones/trial/audit/records），README 一页读懂四件套与验证命令？ | 目录扫描 + check_package | README.md / check_package 4/4 |
| R02 | 报告为可读 UTF-8 JSON，含分组通过数与失败 ID 清单（56/56、32/56）？ | 读取 verifier/*.json | verifier/report.json、starter-report.json |
| R03 | 基线 vs 参考解对比表含真实数字与预算列、无占位符？ | 读取 BASELINE.md、BENCHMARKS.md | BENCHMARKS.md §1–2 |
| R04 | DESIGN.md 用表格列出缺口、根因与对应文件/迁移，可读？ | 读取 DESIGN.md | DESIGN.md §1 |

## 功能（10 条）

| ID | 判定标准（是/否） | 判定方法 | 证据 |
| --- | --- | --- | --- |
| R05 | initial 可在新库 migrate + seed（full/small）且 16 条契约测试通过？ | 复跑 / S02 | logs/legacy-tests.log |
| R06 | 9 个业务 API 契约在 initial 与 reference 均与独立 SQL oracle 一致（G01–G12）？ | verifier G 组 | report.json G=12/12 |
| R07 | `/metrics` 需 X-Metrics-Token（401/200）、导出 7 族且不泄露内部 SLO 直方图？ | E01/E02 | report.json E01/E02 |
| R08 | 计数器随真实流量精确变化、gauge 等于实时 SQL 计数？ | E03/E04 | report.json E03/E04 |
| R09 | 结构化 JSON 日志字段齐全且与具体请求可关联？ | E08 | report.json E08 |
| R10 | X-Request-Id/X-Trace-Id 传播正确（含 401 与缺省）且日志同 id？ | E09 | report.json E09 |
| R11 | trace 上下文写入 outbox.trace_context 并经 push/deliver 原样返回？ | E10 | report.json E10 |
| R12 | `/healthz` 依赖感知：DB 断 503、队列 ≥1000 503、恢复 200？ | E05/E06/E07 | report.json E05–E07 |
| R13 | `/api/v1/internal/slo` 返回分位/目标/slo_met，samples 随业务请求增长？ | E11/C06 | report.json E11/C06 |
| R14 | `chat_audit` 存在；删除/投递写审计且 detail 仅存哈希不含明文？ | E12/C03/C04 | report.json E12/C03/C04 |

## 定量（10 条）

| ID | 判定标准（是/否） | 判定方法 | 证据 |
| --- | --- | --- | --- |
| R15 | reference 56/56 PASS；initial 32/56 FAIL 且失败集恰为设计内 24 项？ | run_verifier.py | report.json、starter-report.json |
| R16 | 重度用户会话列表事务 ≤20（6019→4），P95 ≤450 ms？ | P01/P02 | report.json |
| R17 | feed50/100 事务 ≤12（55/105→5/5），P95 ≤180/200 ms？ | P03/P04/P11 | report.json |
| R18 | 轻量会话列表事务 ≤8（9→4），P95 ≤150 ms？ | P07/P08 | report.json |
| R19 | 8 人 group 发消息事务 ≤16（20→15）P95 ≤150 ms；mark_read/presence ≤8？ | P05/P06/P12 | report.json |
| R20 | 并发混合 8×30=240 错误 0，P95 ≤700 ms？ | P09/P10 | report.json |
| R21 | 迁移幂等、3 个性能索引存在、feed EXPLAIN 无 Seq Scan？ | C05 | report.json |
| R22 | metrics/healthz/SQL 队列深度三方相等并随操作变化；online_users 与 SQL 同步？ | C01/C02 | report.json |
| R23 | 审计↔日志↔响应头三方关联；审计计数严格等于操作数且无明文？ | C03/C04 | report.json |
| R24 | 4 feed + 2 healthz + 1 基线 scrape 后 requests_total +7、histogram +7、SLO samples +4？ | C06 | report.json |

## 交付（6 条）

| ID | 判定标准（是/否） | 判定方法 | 证据 |
| --- | --- | --- | --- |
| R25 | ALT 第二正确实现 56/56 PASS；S1–S8 全 FAIL 且命中 must_fail？ | check_discrimination.py | discrimination-report.json |
| R26 | 12 个变异体 12/12 killed（alive=0）？ | mutate_tests.py | mutation-report.json |
| R27 | M1–M5 里程碑 + 依赖图 + 5 检查点全部通过（5/5）？ | milestones/run_all.py | milestones.json、logs/milestones.log |
| R28 | 三档试做（empty/partial/full）+ 独立模型试做记录如实完整？ | 读取 trial/* | trial/TRIAL.md、trial/model-trial/ |
| R29 | 反作弊审计完整（不 import 目标、独立 oracle、一次性库、动态夹具、无网络/凭证）？ | audit/* | ANTI_CHEAT.md、anti_cheat_checks.json |
| R30 | patch 逐字节验证、solve/test bash -n、check_package 4/4 + manifest ok？ | 重放脚本 | logs/patch-apply.log、logs/check_package.log |

## 来源（2 条）

| ID | 判定标准（是/否） | 判定方法 | 证据 |
| --- | --- | --- | --- |
| R31 | 数据 100% 合成（seed=18428，无真实数据/凭证/PII），来源可追溯？ | 读取 SOURCES.md、gen_data.py | SOURCES.md、S03 |
| R32 | LICENSE 为 MIT + 中英双语 AI 训练/评测/改写授权；THIRD-PARTY 许可清单完整？ | 读取 LICENSE、THIRD-PARTY.md | LICENSE、THIRD-PARTY.md |
