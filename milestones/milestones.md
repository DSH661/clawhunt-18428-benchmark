# 里程碑拆解与依赖图（#18428 Relay 可观测性建设）

## 依赖图（DAG）

```
M1 基线复现
  └─> M2 可观测性核心（指标/日志/trace/SLO）
        └─> M3 健康检查/审计/性能索引与查询重写
              └─> M4 独立判分/判别/变异验证
                    └─> M5 试做/反作弊/文档与打包交付
        └───────────────┴─> M5
```

| 里程碑 | 依赖 | 预计耗时 | 主要产出 | 检查点脚本 |
| --- | --- | ---: | --- | --- |
| M1 基线复现 | — | 20 min | `task/TASK.md`、`task/docs/{BASELINE,CAPACITY,repro}.md`；initial 16 契约测试全过 | `milestones/checkpoints/checkpoint_m1.py` |
| M2 可观测性核心 | M1 | 90 min | `chat/observability.py`、`logfmt.py`、`middleware.py`、`views_obs.py`；settings/urls 接入 | `checkpoint_m2.py` |
| M3 健康/审计/性能 | M2 | 75 min | `views.py` 依赖感知 healthz + N+1 修复、`audit.py`、迁移 `0002_audit`、`0003_perf_indexes` | `checkpoint_m3.py` |
| M4 判分/判别/变异 | M3 | 60 min | `verifier/report.json` 56/56、`starter-report.json` 32/56、`discrimination-report.json`（9 变体）、`mutation-report.json`（12 变异） | `checkpoint_m4.py` |
| M5 试做/审计/打包 | M2,M3,M4 | 60 min | `reference-solution.patch`、`rubric.*`、`milestones/*`、`trial/*`、`audit/*`、`records/*`、`MANIFEST.sha256` | `checkpoint_m5.py` |

## 各里程碑检查点（真实运行，见 `logs/milestones.log`）

- **M1**：`task/TASK.md` 含关键契约词；BASELINE 含实测数字 2469.5/6019；CAPACITY 含 1000；对 `task/initial`
  运行 `manage.py check`（rc=0）与 `manage.py test tests.contracts`（Ran 16 tests OK）。
- **M2**：静态核对参考解指标族（7 个公开族 + internal 不外露）、token 校验（compare_digest/X-Metrics-Token）、
  JSON formatter（ts/level/logger/msg/request_id/trace_id）、中间件（uuid4/X-Request-Id/X-Trace-Id/relay.request）、
  SLO 端点；对 `solution/reference` 运行 `manage.py check`（rc=0）。
- **M3**：核对 healthz 依赖探测（SELECT 1 + `RELAY_HEALTH_QUEUE_MAX`）、审计表迁移列（9 列）、
  `write_audit` 在删除与投递两处调用、迁移 0003 三个索引（含部分索引）、views 去除 N+1
  （select_related / Coalesce / Count）；`manage.py check` rc=0。
- **M4**：读取真实报告：reference 56/56、starter 32/56 且失败集=设计 24 项、discrimination `ok=true` 9 变体
  （ALT PASS、S1–S8 FAIL）、mutation 12/12 killed。
- **M5**：核对 `reference-solution.patch` 存在且包含 7 个新增模块/迁移、rubric 32 条、trial（三档 + 模型试做目录）、
  audit 文件、records 文件、milestones/trial/audit 日志存在；输出 `MILESTONES 5/5 OK`。

## 运行

```powershell
python -X utf8 milestones/run_all.py
```

`run_all.py` 依次执行 5 个检查点（每个输出一行 JSON + `[Mx] PASS/FAIL`），最后打印 `MILESTONES 5/5 OK`（或 FAILED）。
检查点只读包内文件与对工作区执行轻量 `manage.py check` / 契约测试，不修改包内容。
