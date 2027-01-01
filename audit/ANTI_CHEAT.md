# 反作弊审计（ANTI_CHEAT）#18428

1. 判分器不 import 目标实现：`verifier/run_verifier.py` 与 `verifier/oracle.py` 只使用标准库 + psycopg，
   从不 `import chat` / `import relay_site`；目标仅作为子进程（`manage.py migrate/seed/runserver`）与 HTTP 服务被黑盒调用。
   （E06 的坏 DB 实例通过 `wsgiref` 辅助脚本在目标自己的子进程中加载 `relay_site.wsgi`，判分器进程本身不 import 目标。）
2. 一次性数据库：每次判分创建 `relay_v_<pid>_<rand>` 库，结束后 `DROP DATABASE ... WITH (FORCE)` 并删除临时拷贝目录
   （`RELAY_VERIFY_KEEP=1` 仅用于调试）。
3. 独立 oracle：期望值由 `oracle.py` 用独立集合式 SQL 复算（会话列表 last_message/unread_count/members_count、消息流分页、
   种子计数、队列深度、在线人数），零容差对比 API JSON 与系统目录/EXPLAIN，不读取目标的实现代码。
4. 动态夹具：`pick_fixtures()` 从实际 seed 数据中选出重度用户、轻量用户、无会话用户、主会话/DM/group 会话
   （不硬编码用户 id / 会话 id；token 从 `chat_users.api_token` 读取）。
5. 数据确定性：`scripts/gen_data.py` 固定种子 18428 + `sample_sha()` 摘要，verifier S03 用 DB 中前 200 条消息独立重算 SHA256
   并对比 `gen_data.sample_sha()`；initial 与 reference 的 `tests/contracts/test_contracts.py`、`scripts/{gen_data,seed,bench}.py`
   逐字节一致（sha256 核对）。
6. 空提交必败：`task/initial` 判分 32/56 FAIL（24 项设计内失败：P01,P02,P03,P05,P07,P11；E01–E12；C01–C06）。
7. 偷懒变体必败：S1 `/metrics` 无 token 保护 → E01；S2 写死 gauges → E04/C01/C02；S3 静态 `/healthz` → E05/E06/E07；
   S4 忽略客户端 X-Trace-Id → E09/C03；S5 outbox trace_id 留空 → E10；S6 删除不写审计 → E12/C03/C04；
   S7 静态 SLO → E11/C06；S8 去索引+恢复 N+1 → P01/P03/P07/P11/C05；各自命中 must_fail
   （`verifier/discrimination-report.json`）。
8. 第二套正确实现可过：ALT-raw-sql（原生 SQL LATERAL 会话列表、JOIN 消息流、原生 SQL healthz，其余复用同一迁移/审计策略）
   56/56 PASS。
9. 变异测试：12 个单点逻辑/契约变异体 M01–M12 全部 killed（`tools/mutate_tests.py`，small 规模快速判分；
   性能/索引类缺陷由全量判别变体 S8 覆盖）。
10. 目标工作区不被污染：判分在 `shutil.copytree` 的临时副本上执行，原 target 目录只读。
11. 无外部网络/服务：判分只访问 `127.0.0.1` 上的目标 runserver / 坏 DB 端口 WSGI 实例与本地 PostgreSQL（静态扫描无外部 URL）。
12. 无凭证/密钥/隐私：源码无真实 token/私钥；数据 100% 合成（虚构姓名/句柄/消息语料，api_token 为 sha256 合成串）。
13. 报告完备：reference/starter/discrimination/mutation 四份报告 56 个 id 齐全（无重复），逐项 evidence 可追溯。
14. 原始日志留证：`logs/` 保存 verifier、bench、discrimination、mutation、trial、milestones、clean-repro、legacy tests 的原始输出。

程序化核对见 `audit/anti_cheat_checks.json`（`python tools/run_anti_cheat.py` 重新生成，16/16 项）。

## 独立模型试做反作弊审计（验收第 5 条）

- **独立会话与沙箱隔离**：模型试做为全新 OpenCode 子会话 `ses_d2ded9e88ffeS4LwEC6AheG0Jr`（agent `general`，
  模型 `opencode-go/deepseek-v4.1-flash`），沙箱目录 `trials/model-trial-1/`（`build/18428/` 下，不随包发布）：
  只含 `TASK.md`、`instruction.md`、`docs/*` 与 `workspace/`（= `task/initial` 25 文件副本）；沙箱内**没有**
  `solution/`、`verifier/`、`oracle.py`、任何报告、其他 build 产物或本包 `pkg/`。
- **prompt**（见 `trial/model-trial/prompt.txt`）：明确只允许读写沙箱内文件，禁止访问沙箱外路径、禁止联网、禁止安装新依赖，
  自测用一次性数据库 `model_trial_18428`，时间预算约 45–60 分钟。
- **改动范围**：模型最终 workspace 与 `task/initial` 的差异见 `trial/model-trial/diff.patch` 与 `changed-files.json`；
  禁改文件（`tests/contracts/test_contracts.py`、`scripts/{gen_data,seed,bench}.py`）与 `requirements.txt`
  逐字节未变（`safety-scan.json`：`frozen_ok=true`、`requirements_unchanged=true`），无任何文件与参考解逐字节相同
  （`identical_to_reference_files=[]`，未复制答案）。
- **判分独立性**：模型离场后由官方 `verifier/run_verifier.py` 在全新临时副本 + 一次性库 `relay_v_*` 上黑盒判分：
  **56/56 PASS**（elapsed 29.8 s，seed 4.6 s；G/P/E/C/R/S 全满；失败项无）。模型改动 6 增 4 改（`chat/obs.py`、
  `chat/views.py`、`chat/models.py`、`relay_site/{settings,urls}.py`、迁移 0002/0003、`chat/management/commands/runserver.py`），
  与参考解实现方式不同（bulk_create、不同模块拆分），说明 verifier 不绑定参考解结构。详见 `trial/model-trial/README.md`、
  `verifier-report.json`、`diff.patch`、`changed-files.json`、`safety-scan.json`。
- **如实说明**：子会话未提供逐条工具调用的原始 transcript 文件（仅保留 prompt、session-meta、最终总结 `result.md`、diff、
  workspace-final.sha256 与官方判分报告），因此 `outside_paths=0` 依据沙箱约束 prompt + 最终 diff 未引入任何参考解/判分器文件 +
  禁改文件逐字节未变 + 无改动文件与 reference 逐字节相同综合判定；本次试做一次即通过（无失败 run 记录），
  三档脚本化试做（empty/partial/full）另见 `trial/trial.json`。
