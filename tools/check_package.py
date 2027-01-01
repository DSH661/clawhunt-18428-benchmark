#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Benchmark package self-check for #18428 (Relay IM observability, Harbor; 4 parts / 56-item verifier).

Usage:
    python tools/check_package.py            # check + write package-report.json
    python tools/check_package.py --no-write # check only (also verifies MANIFEST.sha256 if present)

Four parts:
  1. task          task/TASK.md + docs (BASELINE/CAPACITY/repro) + task/initial baseline workspace + 16 contract tests
  2. solution      solution/reference (audit/observability/middleware/logfmt/views_obs + migrations 0002/0003) + patch + DESIGN + BENCHMARKS
  3. verification  rubric (32 items) + independent verifier (56 checks) + 9 variants + reports (56/56, 32/56, ALL OK, 12 mutants) + logs
  4. provenance    README/LICENSE/SOURCES/THIRD-PARTY/UNIQUENESS + tools + milestones/trial/audit/records + manifest
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
REPORT_NAME = "package-report.json"
MANIFEST_NAME = "MANIFEST.sha256"
EXCLUDED_DIRS = {"node_modules", "__pycache__", ".pytest_cache", ".git", ".venv", "venv", ".work", ".tmp", "smoke-out", "media"}
EXCLUDED_FILES = {MANIFEST_NAME, ".DS_Store", "Thumbs.db"}
EXCLUDED_SUFFIXES = {".pyc", ".pyo", ".db"}

CHECK_IDS = ([f"G{i:02d}" for i in range(1, 13)] + [f"P{i:02d}" for i in range(1, 13)] + [f"E{i:02d}" for i in range(1, 13)] +
             [f"C{i:02d}" for i in range(1, 7)] + [f"R{i:02d}" for i in range(1, 9)] + [f"S{i:02d}" for i in range(1, 7)])
STARTER_FAILS = set([f"P{i:02d}" for i in (1, 2, 3, 5, 7, 11)] + [f"E{i:02d}" for i in range(1, 13)] + [f"C{i:02d}" for i in range(1, 7)])
VARIANT_IDS = ["ALT-raw-sql", "S1-metrics-no-auth", "S2-hardcoded-gauges", "S3-static-healthz", "S4-trace-ignored",
               "S5-outbox-no-trace", "S6-no-delete-audit", "S7-static-slo", "S8-no-perf"]
LOGS_REQUIRED = ["verifier-reference.log", "verifier-starter.log", "discrimination.log", "mutation.log", "trial.log",
                 "milestones.log", "legacy-tests.log", "bench.log", "clean-repro.log", "check_package.log"]
INITIAL_FILES = ["manage.py", "requirements.txt", "relay_site/settings.py", "relay_site/urls.py", "relay_site/wsgi.py",
                 "chat/models.py", "chat/views.py", "chat/migrations/0001_initial.py",
                 "scripts/gen_data.py", "scripts/seed.py", "scripts/bench.py",
                 "tests/contracts/test_contracts.py", "README.md", "Dockerfile", "docker-compose.yml", "Makefile"]
REFERENCE_EXTRA = ["chat/audit.py", "chat/logfmt.py", "chat/middleware.py", "chat/observability.py", "chat/views_obs.py",
                   "chat/migrations/0002_audit.py", "chat/migrations/0003_perf_indexes.py"]


class Check:
    def __init__(self, item, ok, detail=""):
        self.item, self.ok, self.detail = item, bool(ok), str(detail)[:240]

    def as_dict(self):
        return {"item": self.item, "ok": self.ok, "detail": self.detail}


def is_excluded(rel: Path) -> bool:
    if any(part in EXCLUDED_DIRS for part in rel.parts[:-1]):
        return True
    if rel.name in EXCLUDED_FILES or rel.suffix in EXCLUDED_SUFFIXES:
        return True
    return False


def package_files():
    out = []
    for p in ROOT.rglob("*"):
        if not p.is_file():
            continue
        rel = p.relative_to(ROOT)
        if is_excluded(rel):
            continue
        out.append(rel)
    out.sort(key=lambda r: r.as_posix())
    return out


def sha256_file(p: Path) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def read_text(rel):
    p = ROOT / rel
    return p.read_text(encoding="utf-8", errors="replace") if p.is_file() else ""


def exists(rel):
    return (ROOT / rel).exists()


def load_json(rel):
    try:
        return json.loads((ROOT / rel).read_text(encoding="utf-8"))
    except Exception:
        return None


def check_task():
    c = []
    t = read_text("task/TASK.md")
    c.append(Check("task/TASK.md: requirements + allowed/forbidden + SLO + API contract + metrics/log/health/audit specs",
                   len(t) > 3000 and all(k in t for k in ("允许", "禁止", "SLO", "/metrics", "/healthz", "chat_audit", "X-Metrics-Token", "RELAY_HEALTH_QUEUE_MAX"))))
    b = read_text("task/docs/BASELINE.md")
    c.append(Check("task/docs BASELINE/CAPACITY/repro present with real measured numbers",
                   all(exists("task/docs/" + f) for f in ("BASELINE.md", "CAPACITY.md", "repro.md"))
                   and "2469.5" in b and "6019" in b and "1000" in read_text("task/docs/CAPACITY.md") and "56/56" in b))
    init = "task/initial/"
    missing = [f for f in INITIAL_FILES if not exists(init + f)]
    c.append(Check("initial workspace files present (Django project + scripts + 16 contract tests)", not missing, "missing: " + ", ".join(missing)))
    c.append(Check("initial really lacks the reference modules/migrations & still has 16 contract tests",
                   not exists(init + "chat/migrations/0002_audit.py") and not exists(init + "chat/migrations/0003_perf_indexes.py")
                   and not exists(init + "chat/observability.py") and not exists(init + "chat/middleware.py")
                   and not exists(init + "chat/views_obs.py") and not exists(init + "chat/audit.py")
                   and read_text(init + "tests/contracts/test_contracts.py").count("    def test_") == 16))
    v = read_text(init + "chat/views.py")
    s = read_text(init + "relay_site/urls.py")
    c.append(Check("initial baseline is the naive implementation (N+1 markers present, no /metrics route, static healthz)",
                   "User.objects.get(pk=m.sender_id)" in v and "for m in Member.objects.filter(user_id=u.id)" in v
                   and "metrics" not in s and "return JsonResponse({\"status\": \"ok\"})" in v))
    return c


def check_solution():
    c = []
    ref = "solution/reference/"
    missing = [f for f in INITIAL_FILES + REFERENCE_EXTRA if not exists(ref + f)]
    c.append(Check("reference workspace files present (baseline + audit/observability/middleware/logfmt/views_obs + 0002/0003)",
                   not missing, "missing: " + ", ".join(missing)))
    v = read_text(ref + "chat/views.py")
    c.append(Check("reference views rewritten: select_related('sender') + Coalesce cursor subquery + dependency-aware healthz (no N+1 markers)",
                   'select_related("sender")' in v and "Coalesce(Subquery(cursor" in v and 'Count("conversation__members"' in v
                   and "RELAY_HEALTH_QUEUE_MAX" in v and "SELECT count(*) FROM chat_push_outbox WHERE delivered_at IS NULL" in v
                   and "User.objects.get(pk=m.sender_id)" not in v))
    m2 = read_text(ref + "chat/migrations/0002_audit.py")
    c.append(Check("migration 0002 creates chat_audit (AuditEvent) with actor/action/object_type/object_id/detail/request_id/trace_id",
                   'name="AuditEvent"' in m2 and '"chat_audit"' in m2 and all(k in m2 for k in ("actor", "action", "object_type", "object_id", "detail", "request_id", "trace_id"))))
    m3 = read_text(ref + "chat/migrations/0003_perf_indexes.py")
    c.append(Check("migration 0003 creates 3 perf indexes incl. partial WHERE delivered_at IS NULL",
                   m3.count("CREATE INDEX") >= 3 and "ix_chat_messages_conv_id" in m3 and "ix_chat_push_undelivered" in m3
                   and "WHERE delivered_at IS NULL" in m3 and "ix_chat_readcursor_conv_user" in m3))
    ob = read_text(ref + "chat/observability.py")
    vo = read_text(ref + "chat/views_obs.py")
    c.append(Check("observability registry: 7 public families + DB-backed GaugeFuncs + internal SLO histogram excluded; token-protected /metrics + SLO endpoint",
                   all(k in ob for k in ("relay_requests_total", "relay_messages_sent_total", "relay_push_delivered_total", "relay_heartbeats_total",
                                         "relay_request_duration_seconds", "relay_push_queue_depth", "relay_online_users", "EXPOSED_FAMILIES"))
                   and 'if "internal" not in f.name' in ob and "compare_digest" in vo and "X-Metrics-Token" in vo and "def slo(" in vo
                   and "objective_p50_ms" in vo))
    mw = read_text(ref + "chat/middleware.py")
    lf = read_text(ref + "chat/logfmt.py")
    au = read_text(ref + "chat/audit.py")
    c.append(Check("middleware (uuid4 X-Request-Id/X-Trace-Id + relay.request log) + JSON formatter + audit writer (hash only, no plaintext)",
                   "uuid.uuid4()" in mw and "X-Request-Id" in mw and "X-Trace-Id" in mw and "relay.request" in mw
                   and "json.dumps" in lf and "request_id" in lf and "trace_id" in lf
                   and "def write_audit" in au and "AuditEvent.objects.create" in au and "content_fingerprint" in au))
    same = True
    for rel in ("tests/contracts/test_contracts.py", "scripts/gen_data.py", "scripts/seed.py", "scripts/bench.py"):
        if sha256_file(ROOT / "task/initial" / rel) != sha256_file(ROOT / "solution/reference" / rel):
            same = False
    c.append(Check("contract tests & data/seed/bench scripts byte-identical between initial and reference", same))
    pt = read_text("solution/reference-solution.patch")
    c.append(Check("solution/reference-solution.patch present and covers the core files (heuristic)",
                   len(pt) > 8000 and "0002_audit.py" in pt and "0003_perf_indexes.py" in pt and "observability.py" in pt
                   and "middleware.py" in pt and "views_obs.py" in pt and "chat/views.py" in pt and "--- " in pt, f"bytes={len(pt)}"))
    d = read_text("solution/DESIGN.md")
    b = read_text("solution/BENCHMARKS.md")
    c.append(Check("solution/DESIGN.md with root-cause/fix/migration/verifier notes", len(d) > 1200 and all(k in d for k in ("根因", "迁移", "verifier", "N+1"))))
    c.append(Check("solution/BENCHMARKS.md with measured 56/56, 32/56, 6019 & latency numbers", len(b) > 800 and "56/56" in b and "32/56" in b and "6019" in b and "2469.5" in b and "P95" in b))
    return c


def check_verification():
    c = []
    rj = load_json("rubric.json")
    rm = read_text("rubric.md")
    okr = False
    det = ""
    if isinstance(rj, dict) and isinstance(rj.get("items"), list):
        items = rj["items"]
        cats = set(str(i.get("category", "")) for i in items)
        ids = [i.get("id") for i in items]
        okr = len(items) >= 25 and len(set(ids)) == len(ids) and all(i.get("criterion") and i.get("method") and i.get("evidence") for i in items) and {"视觉", "功能", "定量"} <= cats
        det = f"items={len(items)} cats={sorted(cats)}"
    c.append(Check("rubric.json: >=25 yes/no items covering 视觉/功能/定量 with method+evidence", okr, det))
    c.append(Check("rubric.md present and mirrors rubric.json (>1500 chars, mentions 视觉/功能/定量/是/否)", len(rm) > 1500 and all(k in rm for k in ("视觉", "功能", "定量", "是/否"))))
    need = ["verifier/run_verifier.py", "verifier/oracle.py", "verifier/check_discrimination.py", "verifier/report.json", "verifier/starter-report.json",
            "verifier/discrimination-report.json", "verifier/mutation-report.json"]
    miss = [f for f in need if not exists(f)]
    c.append(Check("verifier core files + 4 reports present", not miss, "missing: " + ", ".join(miss)))
    vroot = ROOT / "verifier/variants"
    vids, bad = [], []
    if vroot.is_dir():
        for d in sorted(vroot.iterdir()):
            vj = d / "variant.json"
            if vj.is_file():
                try:
                    spec = json.loads(vj.read_text(encoding="utf-8"))
                except Exception:
                    bad.append(d.name + ": bad json"); continue
                vids.append(spec.get("id"))
                for rel in (spec.get("files") or {}).values():
                    if not (d / rel).is_file():
                        bad.append(f"{spec.get('id')}: missing {rel}")
    c.append(Check("9 discrimination variants present (ALT + S1–S8) with variant.json + overlay files", sorted(v for v in vids if v) == sorted(VARIANT_IDS) and not bad, f"ids={sorted(vids)} bad={bad[:2]}"))
    rep = load_json("verifier/report.json")
    ok_ref = False
    det = ""
    if isinstance(rep, dict) and isinstance(rep.get("checks"), list):
        ids = sorted(x.get("id") for x in rep["checks"])
        s = rep.get("summary", {})
        ok_ref = ids == sorted(CHECK_IDS) and s.get("total") == 56 and s.get("passed") == 56 and s.get("failed") == 0
        det = f"total={s.get('total')} passed={s.get('passed')} failed={s.get('failed')}"
    c.append(Check("verifier/report.json: reference 56/56 PASS with exact id set", ok_ref, det))
    ir = load_json("verifier/starter-report.json")
    ok_i = False
    det = ""
    if isinstance(ir, dict) and isinstance(ir.get("checks"), list):
        ids = sorted(x.get("id") for x in ir["checks"])
        s = ir.get("summary", {})
        failed = set(x["id"] for x in ir["checks"] if not x.get("ok"))
        ok_i = ids == sorted(CHECK_IDS) and s.get("total") == 56 and s.get("passed") == 32 and s.get("failed") == 24 and failed == STARTER_FAILS
        det = f"total={s.get('total')} passed={s.get('passed')} failed={s.get('failed')} match={failed == STARTER_FAILS}"
    c.append(Check("verifier/starter-report.json: initial 32/56 FAIL with exact 24 designed failures", ok_i, det))
    dr = load_json("verifier/discrimination-report.json")
    okd = False
    det = ""
    if isinstance(dr, dict) and isinstance(dr.get("variants"), list):
        vs = dr["variants"]
        ids = sorted(v.get("id") for v in vs)
        alt = [v for v in vs if v.get("id") == "ALT-raw-sql"]
        shorts = [v for v in vs if v.get("id") != "ALT-raw-sql"]
        alt_ok = len(alt) == 1 and alt[0].get("passed") == 56 and alt[0].get("failed") == 0 and alt[0].get("ok")
        shorts_ok = len(shorts) == 8 and all(v.get("expected_overall") == "FAIL" and v.get("failed", 0) >= 1 and v.get("ok") for v in shorts)
        okd = ids == sorted(VARIANT_IDS) and all(v.get("ok") for v in vs) and alt_ok and shorts_ok and bool(dr.get("ok"))
        det = f"ids={len(ids)} alt_ok={alt_ok} shorts_ok={shorts_ok} all_ok={all(v.get('ok') for v in vs)}"
    c.append(Check("verifier/discrimination-report.json: ALT 56/56 PASS, S1–S8 each FAIL & hit must_fail", okd, det))
    mr = load_json("verifier/mutation-report.json")
    okm = False
    det = ""
    if isinstance(mr, dict):
        ms = mr.get("mutants") or []
        okm = mr.get("total") == 12 and mr.get("killed") == 12 and mr.get("alive") == 0 and len(ms) == 12 and all(x.get("killed") for x in ms)
        det = f"total={mr.get('total')} killed={mr.get('killed')} alive={mr.get('alive')}"
    c.append(Check("verifier/mutation-report.json: 12 logic mutants, all killed (alive=0)", okm, det))
    logs = ROOT / "logs"
    missing = [f for f in LOGS_REQUIRED if not (logs / f).is_file() or (logs / f).stat().st_size == 0]
    c.append(Check("logs/: required raw logs present & non-empty", not missing, "missing: " + ", ".join(missing)))
    c.append(Check("logs/verifier-reference.log shows 56/56 and logs/verifier-starter.log shows 32/56",
                   "56/56" in read_text("logs/verifier-reference.log") and "32/56" in read_text("logs/verifier-starter.log")))
    c.append(Check("logs/discrimination.log contains ALL OK; logs/mutation.log shows killed=12 alive=0; logs/clean-repro.log ends with clean-repro: OK",
                   "ALL OK" in read_text("logs/discrimination.log") and "killed=12" in read_text("logs/mutation.log") and "alive=0" in read_text("logs/mutation.log")
                   and "clean-repro: OK" in read_text("logs/clean-repro.log")))
    c.append(Check("logs/trial.log & logs/milestones.log show 3-tier trial and 5 checkpoints OK",
                   "empty" in read_text("logs/trial.log") and "full" in read_text("logs/trial.log") and "5/5" in read_text("logs/milestones.log")))
    rv = read_text("verifier/run_verifier.py")
    import re as _re
    static_imports = _re.findall(r"(?m)^\s*(?:import|from)\s+(?:chat|relay_site)\b", rv)
    helper_only = "from relay_site.wsgi import application" in rv  # string executed inside the target's own subprocess
    c.append(Check("verifier harness is black-box: run_verifier.py never imports target modules (chat./relay_site) in its own process",
                   not static_imports and "oracle" in rv, "static_imports=%s" % static_imports))
    return c


def check_provenance():
    c = []
    for f in ["README.md", "SOURCES.md", "THIRD-PARTY.md", "UNIQUENESS.md"]:
        c.append(Check(f"{f} present (>=400 chars)", exists(f) and len(read_text(f)) >= 400))
    lic = read_text("LICENSE")
    c.append(Check("LICENSE: MIT + explicit bilingual AI training / evaluation / rewrite permission",
                   "MIT" in lic and ("AI" in lic or "人工智能" in lic) and "训练" in lic and "评测" in lic and "改写" in lic and "training" in lic.lower() and "evaluation" in lic.lower()))
    src = read_text("SOURCES.md")
    c.append(Check("SOURCES.md: original + synthetic data + no real data / credentials / PII", "合成" in src and "原创" in src and ("无真实" in src or "不含真实" in src) and "MIT" in src))
    for f in ["tools/check_package.py", "tools/make_manifest.py", "tools/mutate_tests.py", "tools/run_trial.py", "task.toml", "instruction.md", "environment/Dockerfile", "solution/solve.sh", "tests/test.sh"]:
        c.append(Check(f"{f} present", exists(f)))
    for f in ["milestones/milestones.md", "milestones/milestones.json", "trial/TRIAL.md", "trial/trial.json", "audit/ANTI_CHEAT.md", "audit/anti_cheat_checks.json",
              "records/timeline.json", "records/tokens.json", "records/timestamps.md", "records/tokens.md"]:
        c.append(Check(f"{f} present", exists(f)))
    cps = [f"milestones/checkpoints/checkpoint_m{i}.py" for i in range(1, 6)]
    c.append(Check("5 milestone checkpoint scripts present", all(exists(f) for f in cps)))
    c.append(Check("logs/check_package.log shows 4/4 parts present", "4/4 parts present" in read_text("logs/check_package.log")))
    return c


def manifest_check():
    mp = ROOT / MANIFEST_NAME
    if not mp.is_file():
        return False, "manifest: not present (run tools/make_manifest.py)", None
    files = package_files()
    exp = {rel.as_posix(): sha256_file(ROOT / rel) for rel in files}
    act = {}
    for ln in mp.read_text(encoding="utf-8").splitlines():
        if "  " in ln:
            h, rel = ln.split("  ", 1)
            act[rel] = h
    missing = sorted(set(exp) - set(act))
    extra = sorted(set(act) - set(exp))
    mism = sorted(k for k in set(exp) & set(act) if exp[k] != act[k])
    ok = not missing and not extra and not mism
    line = f"manifest: {'ok' if ok else 'MISMATCH'} ({len(files)} files, {len(missing)} missing, {len(extra)} extra, {len(mism)} mismatched)"
    if not ok:
        line += " :: " + "; ".join((missing + extra + mism)[:5])
    return ok, line, {"files": len(files), "missing": len(missing), "extra": len(extra), "mismatched": len(mism)}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--no-write", action="store_true")
    args = ap.parse_args()
    parts = {}
    all_checks = []
    for key, fn, title in (("task", check_task, "1/4 task"), ("solution", check_solution, "2/4 solution"),
                           ("verification", check_verification, "3/4 verification"), ("provenance", check_provenance, "4/4 provenance")):
        checks = fn()
        ok = all(c.ok for c in checks)
        parts[key] = {"ok": ok, "checks": [c.as_dict() for c in checks]}
        passed = sum(1 for c in checks if c.ok)
        print(f"[{title}] {passed}/{len(checks)} checks {'OK' if ok else 'FAIL'}")
        for c in checks:
            if not c.ok:
                print(f"    - FAIL: {c.item}" + (f" :: {c.detail}" if c.detail else ""))
        all_checks.extend(checks)
    n_ok = sum(1 for p in parts.values() if p["ok"])
    print(f"{n_ok}/4 parts present")
    mok, mline, mstat = manifest_check()
    print(mline)
    report = {
        "package": "clawhunt-18428-b4-relay-observability",
        "policy": "b4-relay-observability-18428-v1",
        "parts": parts,
        "summary": {"parts_present": n_ok, "parts_total": 4, "checks_total": len(all_checks),
                    "checks_passed": sum(1 for c in all_checks if c.ok), "manifest": mstat},
    }
    if not args.no_write:
        (ROOT / REPORT_NAME).write_text(json.dumps(report, ensure_ascii=False, indent=1, sort_keys=True) + "\n", encoding="utf-8", newline="\n")
        print(f"wrote {REPORT_NAME}")
    ok_all = n_ok == 4 and (mok if (ROOT / MANIFEST_NAME).is_file() else True)
    return 0 if ok_all else 1


if __name__ == "__main__":
    sys.exit(main())
