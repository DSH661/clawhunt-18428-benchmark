# 来源与授权（SOURCES）

本 #18428 题包（Relay 即时通讯服务可观测性建设）为 **100% 原创 + 固定种子合成** 作品，
无真实聊天/通信数据、无真实个人信息或隐私、无有效凭证、无第三方受版权限制内容：

| 组成部分 | 来源 | 授权 |
|---|---|---|
| `task/TASK.md`、`task/docs/*`、`solution/DESIGN.md`、`README.md`、`rubric.*`、`milestones/`、`trial/`、`audit/`、`records/` | 本会话（W4）原创撰写 | MIT + 中英双语 AI 训练/评测/改写授权（见 `LICENSE`） |
| `task/initial/`（Django 5.2 工程、`chat/views.py` 基线慢实现、`tests/contracts/test_contracts.py` 16 条契约测试） | 原创代码 | 同上 |
| `solution/reference/`（`observability.py`、`middleware.py`、`logfmt.py`、`audit.py`、`views_obs.py`、查询重写、迁移 0002/0003） | 原创代码 | 同上 |
| `verifier/`（`run_verifier.py` 56 项检查、`oracle.py` 独立 SQL oracle、`check_discrimination.py`、8 个偷懒变体 + ALT） | 原创代码 | 同上 |
| `tools/`（`check_package.py`、`make_manifest.py`、`mutate_tests.py`、`run_trial.py`、`gen_records.py`）、`scripts/`（`gen_data.py`、`seed.py`、`bench.py`） | 原创代码 | 同上 |
| 种子数据（5,000 用户 / 3,000 会话 / 12,338 成员 / 300,000 消息 / 2,869 已读游标 / 5,000 心跳 / 120 推送队列） | `scripts/gen_data.py` 以固定种子 `18428` 确定性生成；姓名、句柄、api_token（sha256 十六进制合成串）、消息语料均为算法生成/虚构 | 同上（纯合成，可自由用于训练与评测） |
| 文档中的性能/容量数字 | 本机真实实测日志（`logs/`、`verifier/*.json`） | 同上 |

- 无真实生产数据、无真实聊天内容或用户资料、无 API key / 密码 / token（`api_token` 为 `sha256("relay-synthetic-18428-<id>")` 合成值，不是凭证）。
- 第三方依赖（不随包分发源码）：Django 5.2.20（BSD-3-Clause）、psycopg 3.3.11（LGPL-3.0）、PostgreSQL 16.10（PostgreSQL License）；详见 `THIRD-PARTY.md`。
- 匿名取回后即可离线复现；不需要任何外部账号、服务或商业素材。
