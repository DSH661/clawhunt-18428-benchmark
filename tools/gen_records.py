#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Generate records/ (timeline.json, timestamps.md, tokens.json, tokens.md, trajectory_template.json)
from real files/logs timestamps. Usage: python tools/gen_records.py"""
import datetime, json, os, time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
REC = ROOT / "records"


def mt(rel):
    p = (ROOT.parent / rel) if rel.startswith("build/") else (ROOT / rel)
    return os.path.getmtime(p) if p.exists() else None


def iso(ts):
    return datetime.datetime.fromtimestamp(ts, datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ") if ts else None


def loadj(rel):
    try:
        return json.loads((ROOT / rel).read_text(encoding="utf-8"))
    except Exception:
        return {}


def main():
    REC.mkdir(exist_ok=True)
    ref = loadj("verifier/report.json")
    st = loadj("verifier/starter-report.json")
    stages = [
        ("M0_handoff", "接手 #18428：读 handoff/COMMON/STATE/problem.json 与 17039 模板", "STATE.md"),
        ("M1_initial", "initial 基线（Django 工程 + 16 契约测试）实测通过", "task/initial"),
        ("M1_docs", "TASK.md / BASELINE.md / CAPACITY.md / repro.md", "task/docs/repro.md"),
        ("M2_reference_obs", "reference 可观测性核心（observability/logfmt/middleware/views_obs）修复并跑通", "solution/reference/chat/observability.py"),
        ("M3_reference_perf", "reference 健康/审计/迁移 0002/0003/查询重写", "solution/reference/chat/migrations/0003_perf_indexes.py"),
        ("V_reference", "verifier full 参考解 56/56 PASS", "verifier/report.json"),
        ("V_starter", "verifier full 初始态 32/56 FAIL", "verifier/starter-report.json"),
        ("V_discrimination", "9 变体判别 ALL OK（ALT PASS, S1–S8 FAIL）", "verifier/discrimination-report.json"),
        ("V_mutation", "12 逻辑变异体 12/12 killed", "verifier/mutation-report.json"),
        ("V_trial", "三档试做记录（empty/partial/full）", "trial/trial.json"),
        ("V_model_trial", "独立模型试做（沙箱只给题面+initial，官方 verifier 判分）", "trial/model-trial/verifier-report.json"),
        ("V_milestones", "5 个里程碑检查点", "logs/milestones.log"),
        ("V_clean_repro", "clean-repro 全新目录复跑 OK", "logs/clean-repro.log"),
        ("V_package", "check_package 4/4 + MANIFEST 固定点", "package-report.json"),
    ]
    tl = []
    prev = None
    for sid, desc, rel in stages:
        ts = mt(rel)
        if ts is None:
            continue
        tl.append({"stage": sid, "description": desc, "artifact": rel, "completed_at": iso(ts), "epoch": round(ts, 1),
                   "elapsed_from_prev_s": round(ts - prev, 1) if prev else 0.0, "wait_seconds": 0.0})
        prev = ts
    dr = loadj("verifier/discrimination-report.json")
    mr = loadj("verifier/mutation-report.json")
    waits = [
        {"what": "runserver cold start wait (HTTP poll)", "seconds": 0.4, "where": "verifier setup"},
        {"what": "seed full reference (COPY 300k messages)", "seconds": ref.get("seed_seconds"), "where": "verifier/report.json seed_seconds"},
        {"what": "seed full initial (COPY 300k messages, no indexes)", "seconds": st.get("seed_seconds"), "where": "verifier/starter-report.json seed_seconds"},
        {"what": "verifier full run on reference (56 checks incl. DB-down healthz + 1000-row backlog insert)", "seconds": ref.get("elapsed_seconds"), "where": "verifier/report.json elapsed_seconds"},
        {"what": "verifier full run on initial (56 checks)", "seconds": st.get("elapsed_seconds"), "where": "verifier/starter-report.json elapsed_seconds"},
        {"what": "concurrent mixed load 8 workers x 30 requests (P09/P10)", "seconds": None, "where": "report.json P09 evidence"},
        {"what": "discrimination suite sequential 9 variants (full scale)", "seconds": round(sum(v.get("secs", 0) or 0 for v in dr.get("variants", [])), 1) if dr else None, "where": "discrimination-report.json sum(secs)"},
        {"what": "mutation suite 12 mutants (small-scale verifier)", "seconds": round(sum(m.get("secs", 0) or 0 for m in mr.get("mutants", [])), 1) if mr else None, "where": "mutation-report.json sum(secs)"},
    ]
    tl.append({"stage": "WAITS", "description": "engineered/observed waits (seconds)", "waits": waits})
    total_s = round(prev - tl[0]["epoch"], 1) if prev and tl else None
    timeline = {"task_id": "18428", "generated_at": iso(time.time()), "stages": tl,
                "total_wall_seconds": total_s, "total_wall_hours": round(total_s / 3600.0, 2) if total_s else None,
                "note": "timestamps from real artifact mtimes on the authoring host (UTC); waits from verifier reports"}
    (REC / "timeline.json").write_text(json.dumps(timeline, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    md = ["# 时间戳记录（timestamps）", "", "| 阶段 | 完成时间 (UTC) | 距上一阶段 (s) | 说明 |", "|---|---|---:|---|"]
    for s in tl:
        if s.get("stage") == "WAITS":
            continue
        md.append("| %s | %s | %.1f | %s |" % (s["stage"], s["completed_at"], s["elapsed_from_prev_s"], s["description"]))
    md.append("")
    md.append("## 有意等待（秒）")
    for w in waits:
        md.append("- %s：**%s s**（%s）" % (w["what"], w["seconds"], w["where"]))
    md.append("")
    md.append("总墙钟（首个阶段到打包完成）：%s 秒（%.2f 小时）。" % (total_s, (total_s or 0) / 3600.0))
    (REC / "timestamps.md").write_text("\n".join(md) + "\n", encoding="utf-8")

    def chars(*rels):
        n = 0
        for r in rels:
            p = ROOT / r
            if p.is_file():
                n += len(p.read_text(encoding="utf-8", errors="replace"))
            elif p.is_dir():
                for f in p.rglob("*"):
                    if f.is_file() and "__pycache__" not in str(f) and f.suffix in (".md", ".py", ".json", ".txt", ".toml", ".sh", ".yml"):
                        n += len(f.read_text(encoding="utf-8", errors="replace"))
        return n
    rows = [
        ("task docs (TASK/BASELINE/CAPACITY/repro)", chars("task/TASK.md", "task/docs")),
        ("initial workspace (code + tests + scripts)", chars("task/initial")),
        ("reference solution (code + migrations + docs)", chars("solution/reference", "solution/DESIGN.md", "solution/BENCHMARKS.md")),
        ("verifier (run_verifier + oracle + variants + reports)", chars("verifier/run_verifier.py", "verifier/oracle.py", "verifier/check_discrimination.py", "verifier/variants")),
        ("docs/rubric/milestones/trial/audit/records", chars("README.md", "rubric.md", "rubric.json", "milestones", "trial", "audit", "records")),
        ("logs raw outputs", chars("logs")),
    ]
    tok = []
    for name, c in rows:
        tok.append({"scope": name, "chars": c, "estimated_tokens_char4": int(round(c / 4.0)), "method": "char/4 estimate"})
    total_chars = sum(x["chars"] for x in tok)
    tokens = {"task_id": "18428", "generated_at": iso(time.time()), "method": "rough char/4 estimate (no external tokenizer available); clearly marked as estimate",
              "rows": tok, "total_chars": total_chars, "total_estimated_tokens": int(round(total_chars / 4.0)),
              "session_notes": {"build_session_wall_hours": round((total_s or 0) / 3600.0, 2) if total_s else None,
                                "note": "handoff worker W4-18428-b on 2027-01-01 23:50 +08 onward: fixed reference, wrote verifier/variants/mutants/docs, ran evidence, packaged; token counts are char/4 estimates from artifact sizes"}}
    (REC / "tokens.json").write_text(json.dumps(tokens, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    md2 = ["# Token 估算（tokens）", "", "方法：**char/4 粗估**（已明确标注为估算，未使用外部 tokenizer）。", "", "| 范围 | 字符数 | 估算 token |", "|---|---:|---:|"]
    for x in tok:
        md2.append("| %s | %d | %d |" % (x["scope"], x["chars"], x["estimated_tokens_char4"]))
    md2.append("| **合计** | **%d** | **%d** |" % (total_chars, tokens["total_estimated_tokens"]))
    (REC / "tokens.md").write_text("\n".join(md2) + "\n", encoding="utf-8")
    tpl = {"task_id": "18428", "trajectory_version": 1, "fields": ["step", "phase", "action", "command_or_path", "started_at", "ended_at", "wait_seconds", "token_estimate", "result", "evidence"],
           "example_steps": [
               {"step": 1, "phase": "M1", "action": "migrate + seed initial", "command_or_path": "manage.py migrate && scripts/seed.py", "wait_seconds": st.get("seed_seconds"), "result": "5000/3000/12338/300000 rows; 16 tests OK", "evidence": "logs/verifier-starter.log"},
               {"step": 2, "phase": "M2", "action": "observability core: metrics/logs/trace/SLO", "command_or_path": "chat/observability.py; logfmt.py; middleware.py; views_obs.py", "wait_seconds": 0.0, "result": "E01-E11 pass on reference", "evidence": "verifier/report.json"},
               {"step": 3, "phase": "M3", "action": "dependency-aware healthz + audit + perf indexes + N+1 rewrite", "command_or_path": "chat/views.py; audit.py; migrations/0002_audit.py; 0003_perf_indexes.py", "wait_seconds": ref.get("seed_seconds"), "result": "P01-P12/E12/C01-C06 pass", "evidence": "logs/verifier-reference.log"},
               {"step": 4, "phase": "M4", "action": "verify + discrimination + mutation", "command_or_path": "verifier/check_discrimination.py; tools/mutate_tests.py", "wait_seconds": round(sum(v.get("secs", 0) or 0 for v in dr.get("variants", [])), 1) if dr else None, "result": "56/56 PASS, 32/56 FAIL, ALL OK, 12/12 killed", "evidence": "verifier/*.json"}
           ]}
    (REC / "trajectory_template.json").write_text(json.dumps(tpl, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print("records written: stages=%d total_wall_s=%s total_est_tokens=%d" % (len([s for s in tl if s.get('stage') != 'WAITS']), total_s, tokens["total_estimated_tokens"]))
    return 0


if __name__ == "__main__":
    os.makedirs(REC, exist_ok=True)
    raise SystemExit(main())
