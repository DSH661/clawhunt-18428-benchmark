# TRIAL — 三档试做记录（#18428 Relay 可观测性建设）

试做方式：三档**脚本化 solve 尝试**（empty = 原始 initial；partial = 保留可观测性但去掉性能索引并恢复 N+1 的 S8-no-perf；full = 参考解），每档均由独立 verifier 在真实 PostgreSQL 16.10 全量数据（5000 用户 / 3000 会话 / 300000 消息）上黑盒判分。真实独立模型试做见 `trial/model-trial/`。

| 档位 | 说明 | 结果 | 通过/总数 | 失败 ID | 耗时 |
|---|---|---|---:|---|---:|
| empty | empty submission = untouched task/initial (no metrics/logs/trace/healt | FAIL | 32/56 | C01, C02, C03, C04, C05, C06, E01, E02, E03, E04, E05, E06, E07, E08, E09, E10, E11, E12, P01, P02, P03, P05, P07, P11 | 66.6 s |
| partial | partial solution = S8-no-perf variant (observability kept, perf migrat | FAIL | 50/56 | C05, P01, P02, P03, P07, P11 | 56.6 s |
| full | reference solution (metrics + JSON logs + trace + healthz + SLO + audi | PASS | 56/56 |  | 28.6 s |

- empty（initial）失败在性能预算（P01,P02,P03,P05,P07,P11）、全部可观测性证据（E01–E12）与交叉一致性（C01–C06）；
- partial（S8-no-perf）可观测性全过，但性能事务预算/索引/EXPLAIN 不过（P01,P03,P07,P11,C05 等），证明「只做可观测性不修性能」不可通过；
- full（参考解）56/56 全过。
- 时间戳/等待/token：见 `records/timeline.json`、`records/tokens.json`；三档试做耗时即 verifier 实测耗时。

## 真实独立模型试做（`trial/model-trial/`）

- 独立 OpenCode 子会话 `ses_d2ded9e88ffeS4LwEC6AheG0Jr`（模型 `opencode-go/deepseek-v4.1-flash`），沙箱仅含 TASK.md / instruction.md / docs 与 task/initial 的 25 文件副本，不含 solution/verifier/报告。
- 模型自主改动 10 个文件（6 增 + 4 改：`chat/obs.py`、`chat/views.py`、`chat/models.py`、`relay_site/{settings,urls}.py`、迁移 0002/0003、`chat/management/commands/runserver.py` 等），禁改文件逐字节未变。
- 模型离场后由官方 `verifier/run_verifier.py` 在全新临时副本 + 一次性库上黑盒判分：**56/56 PASS**（elapsed 29.8 s，seed 4.6 s；失败项：无）。详见 `trial/model-trial/README.md`、`verifier-report.json`、`diff.patch`、`safety-scan.json`。
