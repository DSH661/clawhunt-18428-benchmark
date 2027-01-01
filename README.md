# ClawHunt #18428 — Relay 即时通讯可观测性建设（Harbor 题包）

B4 超长程工程任务环境：**可观测性建设 · 即时通讯 · 困难**。一个功能完整但"可观测性为零"的
Django 5.2 + PostgreSQL 16 即时通讯服务（会话/消息/已读游标/在线心跳/推送队列，合成数据
5000 用户 / 3000 会话 / 12338 成员 / 300000 消息），要求在不破坏 16 条契约测试的前提下，
补齐 token 保护的 Prometheus `/metrics`、JSON 结构化日志、request/trace id 全链路传播、
依赖感知 `/healthz`、内部 SLO 端点、`chat_audit` 审计表、性能索引与 N+1 查询重写。

## 目录（四件套 / 4 部分）

```
instruction.md / task.toml           Harbor 任务说明与元数据
task/TASK.md                         题目（要求、允许/禁止、完成标准）
task/docs/{BASELINE,CAPACITY,repro}.md  基线实测、容量/索引/阈值、复现指南
task/initial/                        初始基线工作区（Django 工程 + 16 契约测试，可运行）
solution/reference/                  参考解（可观测性 + 审计 + 迁移 0002/0003 + 查询重写）
solution/reference-solution.patch    在 initial 上 git apply 后逐字节等于 reference
solution/{DESIGN,BENCHMARKS}.md      设计说明与实测基准
solution/solve.sh, tests/test.sh     Harbor 参考解/判分入口（bash -n 检查；本机无 Docker/bash 未执行 Docker）
verifier/{run_verifier,oracle,check_discrimination}.py  独立黑盒判分器（56 检查）与 9 判别变体
verifier/{report,starter-report,discrimination-report,mutation-report}.json  实测报告
rubric.json / rubric.md              32 条是/否验收 rubric（视觉/功能/定量/交付/来源）
milestones/                          M1–M5 里程碑、依赖图、5 个检查点脚本（实测 5/5）
trial/                               三档试做（empty/partial/full）+ 独立模型试做记录
audit/{ANTI_CHEAT.md,anti_cheat_checks.json}  反作弊审计
records/{timeline,tokens,timestamps}.{json,md}、trajectory_template.json  时间戳/token 记录
logs/                                原始运行日志（verifier/discrimination/mutation/trial/milestones/...）
tools/                               check_package.py、make_manifest.py、mutate_tests.py、run_trial.py、gen_records.py
environment/Dockerfile               Harbor 镜像定义（未在本机执行 Docker）
MANIFEST.sha256 / package-report.json  文件清单与自检报告
```

## 实测结果（本机 Windows 11 + PostgreSQL 16.10 + Python 3.12，全部真实运行）

| 项 | 结果 |
| --- | --- |
| 参考解 `solution/reference` | **56/56 PASS**（28.6 s，seed 4.0 s；`verifier/report.json`） |
| 空提交 `task/initial` | **32/56 FAIL**（66.6 s；24 项设计内失败：P01,P02,P03,P05,P07,P11；E01–E12；C01–C06） |
| 判别变体 | ALT-raw-sql 56/56 PASS；S1–S8 全部 FAIL 且命中 must_fail（`discrimination-report.json`） |
| 变异测试 | 12 变异体 12/12 killed，alive=0（`mutation-report.json`，small 规模快速判分） |
| 三档试做 | empty FAIL / partial FAIL / full PASS（`trial/trial.json`） |
| 里程碑检查点 | M1–M5 5/5 OK（`logs/milestones.log`） |
| 独立模型试做 | 56/56 PASS（沙箱只给题面+initial；29.8 s；`trial/model-trial/`） |
| 包自检 | `4/4 parts present` + `manifest: ok`（`logs/check_package.log`） |
| 基线 → 参考解核心数字 | 重度用户会话列表事务 6019→4、P50 2469.5→184.9 ms；feed50 事务 55→5；feed100 事务 95→5 |

## 复现（题包根目录）

```powershell
$env:PYTHONUTF8="1"; $env:RELAY_DB_PORT="54330"; $env:RELAY_DB_USER="postgres"
python -X utf8 verifier/run_verifier.py --target solution/reference --out verifier/report.json
python -X utf8 verifier/run_verifier.py --target task/initial       --out verifier/starter-report.json
python -X utf8 verifier/check_discrimination.py
python -X utf8 tools/mutate_tests.py
python -X utf8 tools/run_trial.py
python -X utf8 milestones/run_all.py
python -X utf8 tools/check_package.py
python -X utf8 tools/make_manifest.py
python -X utf8 tools/check_package.py --no-write
```

verifier 不 import 目标代码：复制目标到临时目录、建一次性库 `relay_v_<pid>_<rand>`、执行目标自己的
`manage.py migrate` / `scripts/seed.py` / `runserver`，只通过 HTTP、独立 psycopg 连接、系统目录/EXPLAIN
和进程 stdout 日志判分；期望值由 `oracle.py` 独立 SQL 复算。详见 `task/docs/repro.md`。

## 边界说明

- 交付内容为基准题包与运行记录，不含任何真实生产数据、有效凭证、个人隐私或第三方受限素材；
  全部数据为固定种子合成（`scripts/gen_data.py`，seed=18428）。
- 授权：MIT + 中英双语 AI 训练/评测/改写授权（见 `LICENSE`）；来源见 `SOURCES.md`，第三方依赖见 `THIRD-PARTY.md`。
- 本机无 Docker / make / bash：`environment/Dockerfile`、`docker-compose.yml`、`Makefile`、`solve.sh`、`test.sh`
  仅作参考与 Harbor 规范，未在造题机执行 Docker；`solve.sh`/`test.sh` 已做 `bash -n` 语法检查。
