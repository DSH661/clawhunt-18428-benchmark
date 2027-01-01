#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Discrimination suite for #18428: ALT (2nd correct implementation) must PASS 56/56;
S1–S8 shortcut variants must FAIL and hit their must_fail / must_pass expectations.

Usage:
    python verifier/check_discrimination.py                 # all 9 variants (full-scale verifier)
    python verifier/check_discrimination.py --only ALT S1   # subset (merges into discrimination-report.json)
Env: RELAY_DB_HOST/RELAY_DB_PORT/RELAY_DB_USER/RELAY_DB_PASSWORD (same as verifier); RELAY_DISC_SCALE=full|small (default full)
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

VERIFIER = Path(__file__).resolve().parent
PKG = VERIFIER.parent
REF = PKG / "solution" / "reference"
VROOT = VERIFIER / "variants"
WORK = VERIFIER / ".work" / "disc"
OUT = VERIFIER / "discrimination-report.json"
SKIP = ("__pycache__", "*.pyc", "*.pyo", ".pytest_cache", ".git", ".work", "media", "node_modules")


def build_ws(vdir: Path, vid: str, spec: dict) -> Path:
    base = WORK / vid
    ws = base / "ws"
    if base.exists():
        shutil.rmtree(base, ignore_errors=True)
    ws.parent.mkdir(parents=True, exist_ok=True)
    shutil.copytree(REF, ws, ignore=shutil.ignore_patterns(*SKIP))
    for rel in spec.get("delete") or []:
        p = ws / rel
        if p.is_dir():
            shutil.rmtree(p)
        elif p.exists():
            p.unlink()
    for rel, src in (spec.get("files") or {}).items():
        dst = ws / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(vdir / src, dst)
    return ws


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--only", nargs="*", default=None)
    args = ap.parse_args()
    only = set(args.only or [])
    scale = os.environ.get("RELAY_DISC_SCALE", "full")
    env = dict(os.environ)
    env["RELAY_VERIFY_SCALE"] = scale
    dirs = sorted(d for d in os.listdir(VROOT) if (VROOT / d / "variant.json").is_file())
    prev = {}
    if OUT.is_file():
        try:
            old = json.loads(OUT.read_text(encoding="utf-8"))
            prev = {v["id"]: v for v in old.get("variants", [])}
        except Exception:
            prev = {}
    entries = dict(prev)
    for d in dirs:
        vdir = VROOT / d
        spec = json.loads((vdir / "variant.json").read_text(encoding="utf-8"))
        vid = spec.get("id") or d
        if only and vid not in only and d not in only:
            continue
        t0 = time.time()
        try:
            ws = build_ws(vdir, vid, spec)
            out = WORK / vid / "report.json"
            print(f"[{time.strftime('%H:%M:%S')}] running verifier on {vid} ({d}) scale={scale} ...", flush=True)
            r = subprocess.run([sys.executable, "-X", "utf8", str(VERIFIER / "run_verifier.py"), "--target", str(ws), "--out", str(out)],
                               cwd=str(PKG), env=env, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=1800)
            if not out.is_file():
                raise RuntimeError("no report: " + ((r.stderr or r.stdout or "")[-200:]).replace("\n", " "))
            rep = json.loads(out.read_text(encoding="utf-8"))
            by = {c["id"]: c for c in rep["checks"]}
            failed_ids = sorted(k for k, c in by.items() if not c["ok"])
            passed, failed = rep["summary"]["passed"], rep["summary"]["failed"]
            problems = []
            exp = spec.get("expected_overall")
            if exp == "FAIL":
                if failed == 0:
                    problems.append("expected FAIL but all passed")
                for cid in spec.get("must_fail") or []:
                    if cid not in by:
                        problems.append("must_fail missing " + cid)
                    elif by[cid]["ok"]:
                        problems.append("must_fail actually PASS " + cid)
            else:
                if failed != 0:
                    problems.append("expected PASS but failed " + ",".join(failed_ids[:10]))
            for cid in spec.get("must_pass") or []:
                if cid not in by:
                    problems.append("must_pass missing " + cid)
                elif not by[cid]["ok"]:
                    problems.append("must_pass actually FAIL " + cid + ": " + str(by[cid].get("evidence", ""))[:90])
            ok = len(problems) == 0
            entry = {"id": vid, "dir": d, "kind": spec.get("kind"), "title": spec.get("title", ""), "expected_overall": exp,
                     "ok": ok, "passed": passed, "failed": failed, "failed_ids": failed_ids, "problems": problems, "secs": round(time.time() - t0, 1),
                     "must_fail": spec.get("must_fail") or [], "must_pass": spec.get("must_pass") or []}
            entries[vid] = entry
            print(("[OK ] " if ok else "[FAIL] ") + f"{vid}: passed={passed} failed={failed} failed_ids={failed_ids[:10]}" + ("" if ok else f" problems={problems}"), flush=True)
        except Exception as e:
            entry = {"id": vid, "dir": d, "kind": spec.get("kind"), "title": spec.get("title", ""), "expected_overall": spec.get("expected_overall"),
                     "ok": False, "passed": 0, "failed": 0, "failed_ids": [], "problems": ["exception: " + str(e)[:240]], "secs": round(time.time() - t0, 1)}
            entries[vid] = entry
            print(f"[FAIL] {vid}: exception {str(e)[:200]}", flush=True)
        ordered = [entries[k] for k in sorted(entries)]
        all_ok = len(ordered) >= 1 and all(v.get("ok") for v in ordered)
        report = {"ok": all_ok and len(ordered) == 9, "base": "solution/reference", "scale": scale,
                  "variants": ordered, "checked_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}
        OUT.write_text(json.dumps(report, ensure_ascii=False, indent=1) + "\n", encoding="utf-8", newline="\n")
    report = json.loads(OUT.read_text(encoding="utf-8"))
    ok = bool(report.get("ok")) and all(v.get("ok") for v in report.get("variants", []))
    print(("discrimination: ALL OK -> " if ok else "discrimination: FAILED/INCOMPLETE -> ") + "verifier/discrimination-report.json")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
