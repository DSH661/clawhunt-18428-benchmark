# 时间戳记录（timestamps）

| 阶段 | 完成时间 (UTC) | 距上一阶段 (s) | 说明 |
|---|---|---:|---|
| M1_initial | 2027-01-01T16:23:58Z | 0.0 | initial 基线（Django 工程 + 16 契约测试）实测通过 |
| M1_docs | 2027-01-01T16:22:51Z | -66.5 | TASK.md / BASELINE.md / CAPACITY.md / repro.md |
| M2_reference_obs | 2027-01-01T15:54:43Z | -1688.2 | reference 可观测性核心（observability/logfmt/middleware/views_obs）修复并跑通 |
| M3_reference_perf | 2027-01-01T14:37:45Z | -4617.7 | reference 健康/审计/迁移 0002/0003/查询重写 |
| V_reference | 2027-01-01T16:35:12Z | 7046.3 | verifier full 参考解 56/56 PASS |
| V_starter | 2027-01-01T16:36:19Z | 66.8 | verifier full 初始态 32/56 FAIL |
| V_discrimination | 2027-01-01T17:22:11Z | 2752.3 | 9 变体判别 ALL OK（ALT PASS, S1–S8 FAIL） |
| V_mutation | 2027-01-01T17:22:13Z | 2.4 | 12 逻辑变异体 12/12 killed |
| V_trial | 2027-01-01T17:27:56Z | 342.4 | 三档试做记录（empty/partial/full） |
| V_model_trial | 2027-01-01T17:10:46Z | -1029.3 | 独立模型试做（沙箱只给题面+initial，官方 verifier 判分） |
| V_milestones | 2027-01-01T17:22:13Z | 686.6 | 5 个里程碑检查点 |
| V_clean_repro | 2027-01-01T16:34:40Z | -2852.8 | clean-repro 全新目录复跑 OK |
| V_package | 2027-01-01T17:22:14Z | 2853.3 | check_package 4/4 + MANIFEST 固定点 |

## 有意等待（秒）
- runserver cold start wait (HTTP poll)：**0.4 s**（verifier setup）
- seed full reference (COPY 300k messages)：**4.0 s**（verifier/report.json seed_seconds）
- seed full initial (COPY 300k messages, no indexes)：**4.0 s**（verifier/starter-report.json seed_seconds）
- verifier full run on reference (56 checks incl. DB-down healthz + 1000-row backlog insert)：**28.6 s**（verifier/report.json elapsed_seconds）
- verifier full run on initial (56 checks)：**66.6 s**（verifier/starter-report.json elapsed_seconds）
- concurrent mixed load 8 workers x 30 requests (P09/P10)：**None s**（report.json P09 evidence）
- discrimination suite sequential 9 variants (full scale)：**338.0 s**（discrimination-report.json sum(secs)）
- mutation suite 12 mutants (small-scale verifier)：**396.9 s**（mutation-report.json sum(secs)）

总墙钟（首个阶段到打包完成）：3495.8 秒（0.97 小时）。
