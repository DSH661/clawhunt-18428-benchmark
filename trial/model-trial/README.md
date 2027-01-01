# 真实独立模型试做记录（#18428 Relay 可观测性建设）

## 1. 试做方式与隔离

- **独立会话**：全新 OpenCode 子会话 `ses_d2ded9e88ffeS4LwEC6AheG0Jr`（agent `general`，模型 `opencode-go/deepseek-v4.1-flash`）。
- **沙箱目录**：`build/18428/trials/model-trial-1/`（不随包发布），其中：
  - `TASK.md`、`instruction.md`、`docs/{BASELINE,CAPACITY,repro}.md` —— 只给题面；
  - `workspace/` —— `task/initial` 的 25 文件副本（Django 5.2 + PostgreSQL 16 基线工程 + 16 条契约测试）；
  - **没有** `solution/`、`verifier/`、`oracle.py`、任何报告或其他 build 产物。
- **prompt**：见 `prompt.txt`；明确只允许读写沙箱内文件、禁止访问沙箱外路径、禁止联网、禁止安装新依赖；
  自测用一次性数据库 `model_trial_18428`（PG 127.0.0.1:54330）；时间预算约 45–60 分钟。
- **模型自测环境**：与出题实测相同的 Windows 11 + venv312 + PostgreSQL 16.10；模型自行执行 `manage.py migrate`、
  `scripts/seed.py`（full）、`manage.py test tests.contracts`、起 runserver 手工验证，无官方 verifier 可用。

## 2. 模型改动（`changed-files.json` / `diff.patch`）

| 类型 | 文件 |
| --- | --- |
| 新增 | `chat/obs.py`（JSON 日志 formatter、请求/trace 中间件、指标注册表与 Prometheus 文本导出、SLO 采样、审计写入）、`chat/migrations/0002_audit.py`、`chat/migrations/0003_perf_indexes.py`、`chat/management/commands/runserver.py`（坏 DB 时跳过启动期迁移检查，保证坏库实例可启动并由 /healthz 返回 503）、`chat/management/{__init__,commands/__init__}.py` |
| 修改 | `chat/views.py`（/metrics、/api/v1/internal/slo、依赖感知 /healthz、LATERAL/子查询消除 N+1、发送/删除/投递接入指标与审计、trace_context）、`chat/models.py`（`ChatAudit` 模型 + 3 个索引定义）、`relay_site/settings.py`（中间件 + JSON LOGGING）、`relay_site/urls.py`（新路由） |

- 合计：新增 6 文件、修改 4 文件、删除 0；`diff.patch` 876 行 / 约 33.5 KB。
- 禁改文件（`tests/contracts/test_contracts.py`、`scripts/{gen_data,seed,bench}.py`）与 `requirements.txt` 逐字节未变；
  无任何改动文件与 `solution/reference` 逐字节相同（`safety-scan.json`：`frozen_ok=true`、`unchanged=true`、`identical_to_reference_files=[]`）。

## 3. 模型自报自测结果（如实转述，见 `result.md`）

- `manage.py check` 通过；`migrate` 成功应用 0001/0002/0003，重复 migrate 无操作、`migrate --check` rc=0；16 条契约测试 OK。
- 自测性能：重度用户会话列表 6 事务 / bench P95 ≈156 ms；feeds 7 事务；8 人 group 发消息 9 事务；
  mark_read 5 / presence 7；并发 8×30 错误 0、P95 ≈233 ms；/healthz 正常 200、积压 1120 → 503、坏端口 → 503 db=error；
  /metrics token 401/200、7 族、gauge 与 SQL 一致；审计与 trace 链路一致。
- 模型声明未完成项：无功能项遗留；仅提到基线 0001 迁移的 `makemigrations --check` 既有漂移警告未改动 0001。

## 4. 官方 verifier 独立判分（`verifier-report.json`）

模型离场后由出题方运行官方 `verifier/run_verifier.py --target <sandbox workspace>`（full 规模，全新临时副本 + 一次性库 `relay_v_*`，
报告 `target` 字段已规范化为 `trials/model-trial-1/workspace`）：

- **结果：56/56 PASS**（elapsed 29.8 s，seed 4.6 s；G 12/12、P 12/12、E 12/12、C 6/6、R 8/8、S 6/6），失败项：无。
- 关键实测：P01 重度会话列表 `xact_med=4`（基线 6019 → 预算 ≤20）；P02 P50 96.1 / P95 104.6 ms；P03/P11 feed `xact_med=5`；
  P05 8 人 group 发消息 `xact_med=7`（模型用 `bulk_create`，比参考解 15 更省）；P10 并发 240 请求错误 0、P95 261.9 ms；
  E03 计数 +3/+2/+1/+6/+7；E04 online 1→2、queue 193==SQL；E05/E06/E07 healthz 200 / 50x db=error / 503 积压后恢复 200；
  E10 trace 贯穿 outbox→deliver；E11 samples 264→269；E12 审计 9 列、哈希无明文；C05/C06 全过。
- 与参考解对比：模型实现同样满足全部 56 项契约，且性能预算余量更大（P02 104.6 ms vs 参考解 206.3 ms；P05 7 事务 vs 15），
  说明 verifier 对不同正确实现（不同模块拆分、bulk_create、原生 SQL、额外 runserver 命令）不敏感、不绑定参考解结构。

## 5. 诚实性与边界说明

- 子会话只返回最终总结与工作区改动，**没有**逐条工具调用 transcript 文件；因此 `safety-scan.json` 的
  `outside_paths=0` 依据「沙箱约束 prompt + 最终 diff 仅改动 workspace 内 10 个文件 + 禁改文件逐字节不变 +
  无文件与参考解相同」综合判定，而不是逐调用 transcript 扫描。
- 本次为一次试做即通过（无失败 run 记录）；三档脚本化试做（empty/partial/full）另见 `trial/trial.json`。
- 模型自报数据（§3）与官方判分（§4）分开标注；官方判分数字以 `verifier-report.json` 为准。
