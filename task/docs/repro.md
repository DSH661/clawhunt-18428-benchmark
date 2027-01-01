# repro — 复现指南（#18428 Relay）

本机环境（出题实测）：Windows 11 原生 + Python 3.12（Django 5.2.20 / psycopg 3.3.11）+
PostgreSQL 16.10（127.0.0.1:54330，user=postgres trust）。**本机没有 Docker / make**，
`environment/Dockerfile`、`docker-compose.yml`、`Makefile` 仅作参考、未在本机执行；全部实测使用原生 PG + venv。

## 1. 环境变量

| 变量 | 默认 | 说明 |
| --- | --- | --- |
| `RELAY_DB_HOST` | `127.0.0.1` | PG 主机 |
| `RELAY_DB_PORT` | `54330` | PG 端口（容器内为 5432） |
| `RELAY_DB_USER` | `postgres` | PG 用户 |
| `RELAY_DB_PASSWORD` | 空 | PG 密码 |
| `RELAY_DB_NAME` | `relay_dev` | 数据库名（每次验证用一次性库） |
| `RELAY_SECRET_KEY` | dev 占位 | Django secret |
| `RELAY_DEBUG` | `1` | 设为 `0` 关闭调试页（verifier 使用） |
| `RELAY_METRICS_TOKEN` | `dev-metrics-token` | `/metrics` 的 `X-Metrics-Token` 期望值 |
| `RELAY_HEALTH_QUEUE_MAX` | `1000` | `/healthz` 队列积压阈值 |
| `RELAY_SLO_OBJECTIVE_P50_MS` / `_P99_MS` | `150` / `500` | SLO 目标 |
| `RELAY_VERIFY_SCALE` | `full` | verifier 规模；`small` = 300/200/20000（仅调试/变异测试） |

## 2. 初始基线（task/initial）

```powershell
cd task/initial
$env:PYTHONUTF8="1"; $env:RELAY_DB_PORT="54330"; $env:RELAY_DB_NAME="relay_18428_init"; $env:RELAY_DEBUG="0"
python -X utf8 manage.py migrate --noinput
python -X utf8 scripts/seed.py                    # full: 约 3.3 s -> sample_sha=fb0132a50410
python -X utf8 manage.py test tests.contracts -v 1   # Ran 16 tests ... OK
python -X utf8 manage.py runserver 127.0.0.1:8000 --noreload
# 另开终端：
python -X utf8 scripts/bench.py --url http://127.0.0.1:8000 --mode convlist --token <重度用户id=2的api_token> --samples 5
```

重度用户 api_token 是合成值：`sha256("relay-synthetic-18428-2")`（seed 写在 `scripts/gen_data.py`），
也可在库内 `SELECT api_token FROM chat_users WHERE id=2` 取得。

## 3. 参考解（solution/reference 或 patch）

```powershell
# 方式 A：直接用 solution/reference
# 方式 B：在 initial 副本上 git apply（逐字节验证等于 reference）
git -c core.autocrlf=false apply solution/reference-solution.patch
```

迁移后数据库应有 0001/0002_audit/0003_perf_indexes 三个迁移与 `chat_audit` 表；
`python -X utf8 manage.py test tests.contracts -v 1` 仍为 16 tests OK。

## 4. 独立 verifier（黑盒，不 import 目标代码）

在题包根 `pkg/` 执行（每次新建一次性库 `relay_v_<pid>_<rand>`，结束 DROP）：

```powershell
$env:PYTHONUTF8="1"; $env:RELAY_DB_PORT="54330"
python -X utf8 verifier/run_verifier.py --target solution/reference --out verifier/report.json
#   -> TOTAL 56/56 passed, 0 failed
python -X utf8 verifier/run_verifier.py --target task/initial --out verifier/starter-report.json
#   -> TOTAL 32/56 passed, 24 failed
python -X utf8 verifier/check_discrimination.py      # ALT PASS + S1..S8 FAIL -> ALL OK
python -X utf8 tools/mutate_tests.py                 # 12 mutants, small scale -> killed=12 alive=0
python -X utf8 tools/run_trial.py                    # 三档 trial.json/TRIAL.md/logs/trial.log
python -X utf8 milestones/run_all.py                 # 5 checkpoints -> MILESTONES 5/5 OK
python -X utf8 tools/check_package.py                # 写 package-report.json
python -X utf8 tools/make_manifest.py                # 写 MANIFEST.sha256
python -X utf8 tools/check_package.py --no-write     # 4/4 parts present + manifest: ok
```

- verifier 环境还会设置 `RELAY_METRICS_TOKEN=verifier-metrics-token-18428` 并使用 `RELAY_DEBUG=0`。
- 调试时可设 `RELAY_VERIFY_KEEP=1` 保留临时目录与一次性库（脚本会打印库名 `relay_v_*`，用完手动 DROP）。
- 重任务（verifier 全量 / discrimination / mutation）建议串行执行并在共享环境使用目录锁。

## 5. Harbor 入口

- `instruction.md` / `task.toml`：Harbor 任务说明与元数据。
- `environment/Dockerfile`：镜像定义（未在本机执行 Docker 构建）。
- `solution/solve.sh`：在目标工作区应用 `reference-solution.patch`。
- `tests/test.sh`：调用 `verifier/run_verifier.py --target ${TARGET:-/workspace} --out ${OUT:-/tmp/relay-verifier-report.json}`。

## 6. 清理

验证创建的一次性库以 `relay_v_` / `relay_18428_` 为前缀，可 `DROP DATABASE ... WITH (FORCE)`；
不要删除或修改不属于本任务的数据库。
