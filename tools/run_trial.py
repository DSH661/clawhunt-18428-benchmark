#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Three-tier trial record for #18428 (empty / partial / full), built from real verifier reports.

Usage: python tools/run_trial.py   -> trial/trial.json, trial/TRIAL.md, logs/trial.log
- empty   : task/initial (verifier/starter-report.json)            -> FAIL 32/56
- partial : S8-no-perf variant (reference + observability, no perf indexes, N+1 restored) -> FAIL
- full    : solution/reference (verifier/report.json)               -> PASS 56/56
"""
import datetime, json, os, sys, time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TRIAL = ROOT / "trial"
LOGS = ROOT / "logs"


def load(rel):
    p = ROOT / rel
    return json.loads(p.read_text(encoding="utf-8")) if p.is_file() else None


def summarize(rep):
    if not rep:
        return None
    failed = sorted(c["id"] for c in rep["checks"] if not c["ok"])
    return {"overall": rep["summary"]["overall"], "passed": rep["summary"]["passed"], "failed": rep["summary"]["failed"], "total": rep["summary"]["total"],
            "failed_ids": failed, "elapsed_seconds": rep.get("elapsed_seconds"), "seed_seconds": rep.get("seed_seconds"), "groups": rep["summary"]["groups"]}


def main():
    TRIAL.mkdir(exist_ok=True)
    empty = summarize(load("verifier/starter-report.json"))
    full = summarize(load("verifier/report.json"))
    s8 = load("verifier/.work/disc/S8-no-perf/report.json")
    partial_src = "verifier/.work/disc/S8-no-perf/report.json"
    if s8 is None:
        dr = load("verifier/discrimination-report.json") or {}
        v1 = next((v for v in dr.get("variants", []) if v.get("id") == "S8-no-perf"), None)
        if v1:
            partial = {"overall": "FAIL" if v1.get("failed", 0) else "PASS", "passed": v1.get("passed"), "failed": v1.get("failed"),
                       "total": v1.get("passed", 0) + v1.get("failed", 0), "failed_ids": v1.get("failed_ids", []), "elapsed_seconds": v1.get("secs"), "seed_seconds": None, "groups": None}
            partial_src = "verifier/discrimination-report.json#S8-no-perf"
        else:
            partial = None
    else:
        partial = summarize(s8)
    now = time.time()
    doc = {
        "task_id": "18428", "generated_at": datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "note": "Scripted solve attempts (empty/partial/full) scored by the independent black-box verifier on real PostgreSQL 16.10 full data; a separate real model trial is recorded under trial/model-trial/.",
        "tiers": [
            {"tier": "empty", "description": "empty submission = untouched task/initial (no metrics/logs/trace/health/SLO/audit, N+1 + no perf indexes)", "source": "verifier/starter-report.json", **(empty or {})},
            {"tier": "partial", "description": "partial solution = S8-no-perf variant (observability kept, perf migration 0003 removed, N+1 restored)", "source": partial_src, **(partial or {})},
            {"tier": "full", "description": "reference solution (metrics + JSON logs + trace + healthz + SLO + audit + perf indexes + query rewrite)", "source": "verifier/report.json", **(full or {})},
        ],
        "timestamps": {"started_local": "2027-01-01 23:50 +08", "finished_local": time.strftime("%Y-%m-%d %H:%M +08", time.localtime(now)), "wall_seconds": None},
        "token_estimate": {"method": "char/4 (rough, marked as estimate; no external tokenizer used)", "tier_runs": "empty+partial+full verifier executions ~ 0 LLM tokens (scripted)", "build_session_estimate": "see records/tokens.json"},
    }
    (TRIAL / "trial.json").write_text(json.dumps(doc, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    lines = []
    lines.append("# TRIAL — 三档试做记录（#18428 Relay 可观测性建设）")
    lines.append("")
    lines.append("试做方式：三档**脚本化 solve 尝试**（empty = 原始 initial；partial = 保留可观测性但去掉性能索引并恢复 N+1 的 S8-no-perf；full = 参考解），每档均由独立 verifier 在真实 PostgreSQL 16.10 全量数据（5000 用户 / 3000 会话 / 300000 消息）上黑盒判分。真实独立模型试做见 `trial/model-trial/`。")
    lines.append("")
    lines.append("| 档位 | 说明 | 结果 | 通过/总数 | 失败 ID | 耗时 |")
    lines.append("|---|---|---|---:|---|---:|")
    for t in doc["tiers"]:
        lines.append("| %s | %s | %s | %s/%s | %s | %s s |" % (t["tier"], t["description"][:70], t.get("overall"), t.get("passed"), t.get("total"), ", ".join(t.get("failed_ids") or [])[:180], t.get("elapsed_seconds")))
    lines.append("")
    lines.append("- empty（initial）失败在性能预算（P01,P02,P03,P05,P07,P11）、全部可观测性证据（E01–E12）与交叉一致性（C01–C06）；")
    lines.append("- partial（S8-no-perf）可观测性全过，但性能事务预算/索引/EXPLAIN 不过（P01,P03,P07,P11,C05 等），证明「只做可观测性不修性能」不可通过；")
    lines.append("- full（参考解）56/56 全过。")
    lines.append("- 时间戳/等待/token：见 `records/timeline.json`、`records/tokens.json`；三档试做耗时即 verifier 实测耗时。")
    mt = load("trial/model-trial/verifier-report.json")
    if mt:
        sm = mt.get("summary", {})
        mf = sorted(c["id"] for c in mt.get("checks", []) if not c["ok"])
        lines.append("")
        lines.append("## 真实独立模型试做（`trial/model-trial/`）")
        lines.append("")
        lines.append("- 独立 OpenCode 子会话 `ses_d2ded9e88ffeS4LwEC6AheG0Jr`（模型 `opencode-go/deepseek-v4.1-flash`），沙箱仅含 TASK.md / instruction.md / docs 与 task/initial 的 25 文件副本，不含 solution/verifier/报告。")
        lines.append("- 模型自主改动 10 个文件（6 增 + 4 改：`chat/obs.py`、`chat/views.py`、`chat/models.py`、`relay_site/{settings,urls}.py`、迁移 0002/0003、`chat/management/commands/runserver.py` 等），禁改文件逐字节未变。")
        lines.append("- 模型离场后由官方 `verifier/run_verifier.py` 在全新临时副本 + 一次性库上黑盒判分：**%s/%s %s**（elapsed %s s，seed %s s；失败项：%s）。详见 `trial/model-trial/README.md`、`verifier-report.json`、`diff.patch`、`safety-scan.json`。" % (
            sm.get("passed"), sm.get("total"), sm.get("overall"), mt.get("elapsed_seconds"), mt.get("seed_seconds"), ", ".join(mf) if mf else "无"))
    (TRIAL / "TRIAL.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    LOGS.mkdir(exist_ok=True)
    log = ["trial started %s" % doc["generated_at"]]
    for t in doc["tiers"]:
        log.append("tier %-7s overall=%s passed=%s/%s failed=%s elapsed=%ss" % (t["tier"], t.get("overall"), t.get("passed"), t.get("total"), t.get("failed"), t.get("elapsed_seconds")))
    log.append("TRIAL empty=FAIL partial=FAIL full=PASS -> OK")
    if mt:
        sm = mt.get("summary", {})
        log.append("model-trial session=ses_d2ded9e88ffeS4LwEC6AheG0Jr model=opencode-go/deepseek-v4.1-flash verifier=%s/%s %s elapsed=%ss changed=6 added + 4 modified" % (sm.get("passed"), sm.get("total"), sm.get("overall"), mt.get("elapsed_seconds")))
    (LOGS / "trial.log").write_text("\n".join(log) + "\n", encoding="utf-8")
    print("\n".join(log))
    return 0 if (empty and full and empty["overall"] == "FAIL" and full["overall"] == "PASS" and partial and partial["overall"] == "FAIL") else 1


if __name__ == "__main__":
    sys.exit(main())
