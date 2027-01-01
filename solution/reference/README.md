# Relay —— 即时通讯服务（initial 基线）

「Relay」是一个 Django 5.2 + PostgreSQL 16 的即时通讯服务：会话（dm/group）、消息、已读游标、
在线心跳、推送投递。本目录是任务题目的 **initial 基线**：业务功能完整（16 条契约测试全绿），
但**可观测性建设项目为零**，且会话列表存在真实的 N+1 性能缺陷。

## 快速开始（原生 PostgreSQL；如用 Docker 见 environment/ 与 docker-compose.yml）

```bash
export RELAY_DB_NAME=relay_dev       # 本机 PG 默认 127.0.0.1:54330（可覆盖 RELAY_DB_HOST/PORT）
python manage.py migrate --noinput
python scripts/seed.py               # 全量：5000 用户 / 3000 会话 / 30 万消息（--scale small 更快）
python manage.py runserver 127.0.0.1:8000 --noreload
```

验证：
```bash
python manage.py test tests.contracts   # 16 条契约测试
python scripts/bench.py --url http://127.0.0.1:8000 --mode convlist --token <TOKEN_OF_USER_2>
```

重度用户 id=2（1200 个 DM 会话成员）的 api_token 可由 seed 确定（合成数据）：
`python -c "from scripts import gen_data; print(gen_data.token_for(2))"`（在 tasks 约束见 TASK.md 与环境）。

## 可观测性缺口（本任务的改造对象，详见 task/TASK.md）

| 缺口 | initial 现状 |
| --- | --- |
| /metrics | 不存在（404），无任何指标导出 |
| 结构化日志 | 默认文本日志，无 request/trace id，机器不可解析 |
| request/trace id | 响应无 X-Request-Id / X-Trace-Id 传播 |
| /healthz | 写死 200，不探测数据库/推送队列等真实依赖 |
| SLO/告警 | 无内部统计端点、无配额口径 |
| 审计 | 无可审计事件表（删除/推送投递无痕迹） |
| 性能 | 会话列表每会话 3 次额外查询（N+1）；缺复合索引 |

> 注意：initial 的 /healthz 是“静态假实现”，仅保证进程存活语义；参考解将改为依赖感知实现。

## 环境

- Python 3.12、Django 5.2.20、psycopg 3.3.11、PostgreSQL 16
- 环境变量：`RELAY_DB_HOST/PORT/USER/PASSWORD/NAME`、`RELAY_SECRET_KEY`、`RELAY_DEBUG`（默认 1）
- 数据全部为确定性合成数据（`scripts/gen_data.py`，seed=18428，无真实个人信息/凭证）

## 许可证

MIT。允许用于 AI 模型训练与评测并允许改写加工（详见软件包根 LICENSE / SOURCES.md）。
