#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Programmatic anti-cheat audit for #18428 -> audit/anti_cheat_checks.json (16 checks)."""
import hashlib, json, re, sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def read(rel):
    p = ROOT / rel
    return p.read_text(encoding="utf-8", errors="replace") if p.is_file() else ""


def load(rel):
    try:
        return json.loads((ROOT / rel).read_text(encoding="utf-8"))
    except Exception:
        return None


def sha(rel):
    p = ROOT / rel
    return hashlib.sha256(p.read_bytes()).hexdigest() if p.is_file() else None


def tree_hashes(base):
    out = {}
    base = ROOT / base
    if not base.is_dir():
        return out
    for p in sorted(base.rglob("*")):
        if p.is_file() and "__pycache__" not in p.parts and p.suffix not in (".pyc", ".pyo"):
            out[p.relative_to(base).as_posix()] = hashlib.sha256(p.read_bytes()).hexdigest()
    return out


def main():
    checks = []

    def add(cid, desc, ok, evidence):
        checks.append({"id": cid, "check": desc, "pass": bool(ok), "evidence": str(evidence)[:300]})

    vfiles = ["verifier/run_verifier.py", "verifier/oracle.py", "verifier/check_discrimination.py"]
    vtext = "\n".join(read(f) for f in vfiles)
    bad_imports = re.findall(r"(?m)^\s*(?:import|from)\s+(?:chat|relay_site)\b", vtext)
    add("A01", "verifier/oracle never import target modules in their own process (E06 helper string runs only in the target subprocess)", not bad_imports,
        "static import scan of verifier/*.py; hits=%s" % bad_imports)
    rv = read("verifier/run_verifier.py")
    add("A02", "verifier creates & drops a throw-away database per run", "CREATE DATABASE %s" in rv and "DROP DATABASE IF EXISTS %s WITH (FORCE)" in rv,
        "run_verifier.py setup()/teardown()")
    orc = read("verifier/oracle.py")
    add("A03", "oracle recomputes expectations with independent SQL (no target view code)",
        "def exp_conversations" in orc and "def exp_feed" in orc and "def exp_counts" in orc and "import chat" not in orc, "verifier/oracle.py")
    add("A04", "fixture users/conversations picked dynamically from seeded data (no hard-coded ids)",
        "def pick_fixtures" in orc and "ORDER BY c DESC, user_id LIMIT 1" in orc, "pick_fixtures() queries actual DB")
    add("A05", "verifier copies target to a temp dir and runs target's own migrate/seed/runserver (black-box)",
        "shutil.copytree" in rv and '"manage.py", "migrate"' in rv and '"scripts/seed.py"' in rv and "runserver" in rv, "setup()")
    s03 = load("verifier/report.json")
    s03ok = False
    if s03:
        c = next((x for x in s03.get("checks", []) if x.get("id") == "S03"), None)
        s03ok = bool(c and c.get("ok"))
    gd = read("task/initial/scripts/gen_data.py")
    add("A06", "deterministic data generator with embedded golden digest (sample_sha) verified against DB",
        "SEED = 18428" in gd and "def sample_sha" in gd and s03ok and sha("task/initial/scripts/gen_data.py") == sha("solution/reference/scripts/gen_data.py"),
        "gen_data SEED=18428 + S03 ok=%s" % s03ok)
    frozen = ["tests/contracts/test_contracts.py", "scripts/gen_data.py", "scripts/seed.py", "scripts/bench.py"]
    same = all(sha("task/initial/" + f) == sha("solution/reference/" + f) for f in frozen)
    ntests = read("task/initial/tests/contracts/test_contracts.py").count("    def test_")
    add("A07", "contract tests frozen: byte-identical initial vs reference, 16 tests", same and ntests == 16, "sha256 match=%s tests=%d" % (same, ntests))
    st = load("verifier/starter-report.json")
    st_ok = bool(st) and st.get("summary", {}).get("passed") == 32 and st.get("summary", {}).get("failed") == 24 and st.get("summary", {}).get("overall") == "FAIL"
    add("A08", "starter (empty submission) fails verifier", st_ok, "starter-report %s/56 FAIL" % (st or {}).get("summary", {}).get("passed"))
    dr = load("verifier/discrimination-report.json") or {}
    vs = dr.get("variants", [])
    alt = [v for v in vs if v.get("id") == "ALT-raw-sql"]
    shorts = [v for v in vs if v.get("id") != "ALT-raw-sql"]
    disc_ok = (bool(dr.get("ok")) and len(vs) == 9 and len(alt) == 1 and alt[0].get("passed") == 56 and alt[0].get("failed") == 0
               and len(shorts) == 8 and all(v.get("expected_overall") == "FAIL" and v.get("failed", 0) >= 1 and v.get("ok") for v in shorts))
    add("A09", "discrimination: ALT 56/56 PASS, S1–S8 all FAIL with must_fail hits", disc_ok,
        "variants=%d alt_ok=%s shorts_fail_ok=%s" % (len(vs), bool(alt and alt[0].get("passed") == 56), len(shorts) == 8 and all(v.get("ok") for v in shorts)))
    mr = load("verifier/mutation-report.json") or {}
    add("A10", "mutation testing: 12 logic mutants, all killed", mr.get("total") == 12 and mr.get("killed") == 12 and mr.get("alive") == 0,
        "total=%s killed=%s alive=%s" % (mr.get("total"), mr.get("killed"), mr.get("alive")))
    ext = re.findall(r"https?://[^\s\"'<>)]+", vtext)
    ext_bad = [u for u in ext if not (u.startswith("http://127.0.0.1") or u.startswith("http://localhost"))]
    add("A11", "verifier only talks to localhost/own DB (no external network)", not ext_bad, "external urls in verifier=%s" % ext_bad[:3])
    pats = [r"sk-[A-Za-z0-9]{20,}", r"ghp_[A-Za-z0-9]{20,}", r"AKIA[0-9A-Z]{16}", r"-----BEGIN [A-Z ]*PRIVATE KEY-----"]
    hits = []
    for p in ROOT.rglob("*"):
        if not p.is_file() or "__pycache__" in p.parts or p.suffix not in (".py", ".md", ".json", ".txt", ".toml", ".yml", ".sh"):
            continue
        if "logs" in p.parts or "verifier" in p.parts and p.name.endswith("report.json"):
            continue
        txt = p.read_text(encoding="utf-8", errors="replace")
        for pat in pats:
            if re.search(pat, txt):
                hits.append(p.relative_to(ROOT).as_posix())
    add("A12", "no real credentials / private keys embedded in package sources", not hits, "pattern hits=%d %s" % (len(hits), hits[:3]))
    add("A13", "dataset is synthetic: gen_data generates names/handles/tokens/messages deterministically (no real PII)",
        "relay-synthetic-%d-%d" in gd and "CORPUS = [" in gd and "hashlib.sha256" in gd, "synthetic generator + SOURCES.md")
    rep = load("verifier/report.json") or {}
    ids = [c.get("id") for c in rep.get("checks", [])]
    add("A14", "reference report has exact 56 unique check ids, all ok",
        len(ids) == 56 and len(set(ids)) == 56 and all(c.get("ok") for c in rep.get("checks", [])),
        "ids=%d unique=%d passed=%s" % (len(ids), len(set(ids)), rep.get("summary", {}).get("passed")))
    mt = ROOT / "trial/model-trial"
    meta = load("trial/model-trial/session-meta.json") or {}
    mrep = load("trial/model-trial/verifier-report.json") or {}
    prompt_ok = (mt / "prompt.txt").is_file() and "禁止访问沙箱外的任何路径" in (mt / "prompt.txt").read_text(encoding="utf-8", errors="replace")
    msum = mrep.get("summary") or {}
    trial_ok = prompt_ok and bool(meta.get("session_id")) and msum.get("total") == 56 and isinstance(msum.get("passed"), int)
    add("A15", "real independent model trial recorded: sandbox-only prompt, session meta, official verifier report",
        trial_ok, "session=%s model=%s verifier=%s/56" % (meta.get("session_id"), meta.get("model"), msum.get("passed")))
    scan = load("trial/model-trial/safety-scan.json") or {}
    add("A16", "model-trial anti-cheat scan (scope/forbidden files/outside paths) clean",
        bool(scan) and scan.get("frozen_ok") is True and scan.get("forbidden_writes", 1) == 0 and scan.get("outside_paths", 1) == 0,
        "frozen_ok=%s forbidden_writes=%s outside_paths=%s" % (scan.get("frozen_ok"), scan.get("forbidden_writes"), scan.get("outside_paths")))
    total = len(checks)
    passed = sum(1 for c in checks if c["pass"])
    doc = {"task_id": "18428", "total": total, "passed": passed, "all_pass": passed == total, "checks": checks}
    out = ROOT / "audit/anti_cheat_checks.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(doc, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print("anti-cheat: %d/%d pass -> %s" % (passed, total, out.relative_to(ROOT).as_posix()))
    for c in checks:
        if not c["pass"]:
            print("  FAIL", c["id"], c["check"], "::", c["evidence"])
    return 0 if passed == total else 1


if __name__ == "__main__":
    sys.exit(main())
