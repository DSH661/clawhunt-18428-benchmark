#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Mutation testing for #18428 (12 logic/contract mutants): each mutant is a single-point defect
applied to the reference workspace; the independent verifier is then run on a temp copy and the
mutant is KILLED iff at least one check fails (and the expected failure id is among them).

Usage:
    python tools/mutate_tests.py                # all 12 mutants (RELAY_VERIFY_SCALE=small: ~20s each)
    python tools/mutate_tests.py --only M01 M05
    python tools/mutate_tests.py --scale full   # slower, optional
Writes verifier/mutation-report.json and prints one line per mutant.
Note: contract/observability mutants are validated with RELAY_VERIFY_SCALE=small (same schema);
query-count/index shortcuts are covered at full scale by discrimination variants S8.
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
REF = ROOT / "solution" / "reference"
OUT = ROOT / "verifier" / "mutation-report.json"
SKIP = ("__pycache__", "*.pyc", "*.pyo", ".pytest_cache", ".git", ".work", "media", "node_modules")

MUTANTS = [
    ("M01", "chat/middleware.py", "忽略客户端 X-Trace-Id（trace_id 总等于 request_id）",
     [('        trace_id = request.headers.get("X-Trace-Id") or request_id', '        trace_id = request_id  # M01')], "E09"),
    ("M02", "chat/views_obs.py", "/metrics 去掉 token 校验",
     [('    if not hmac.compare_digest(token, settings.RELAY_METRICS_TOKEN):', '    if False:  # M02 token check disabled')], "E01"),
    ("M03", "chat/observability.py", "push_queue_depth gauge 写死 0",
     [('    return _db_one("SELECT count(*) FROM chat_push_outbox WHERE delivered_at IS NULL")', '    return 0  # M03')], "E04"),
    ("M04", "chat/observability.py", "online_users gauge 写死 0",
     [('    return _db_one("SELECT count(*) FROM chat_presence WHERE last_heartbeat_at > now() - interval \'60 seconds\'")', '    return 0  # M04')], "E04"),
    ("M05", "chat/views.py", "healthz 忽略推送队列积压阈值",
     [('    queue_ok = db_ok and queue_depth is not None and queue_depth < settings.RELAY_HEALTH_QUEUE_MAX', '    queue_ok = db_ok  # M05')], "E07"),
    ("M06", "chat/views.py", "healthz 数据库异常时把 db 标成 ok",
     [('    except Exception:\n        db_ok = False\n    queue_ok =', '    except Exception:\n        db_ok = True  # M06\n    queue_ok =')], "E06"),
    ("M07", "chat/logfmt.py", "JSON 日志格式化器丢弃上下文字段",
     [('CONTEXT_KEYS = ("request_id", "trace_id", "method", "path", "status", "duration_ms")', 'CONTEXT_KEYS = ()  # M07')], "E08"),
    ("M08", "chat/views.py", "推送队列 trace_context.trace_id 留空",
     [('            ctx = {"trace_id": middleware.get_trace_id() or "", "span": "send_message"}', '            ctx = {"trace_id": "", "span": "send_message"}  # M08')], "E10"),
    ("M09", "chat/views.py", "删除消息不写审计",
     [('    audit_writer.write_audit("user:%d" % u.id, "message.delete", "message", str(mid), detail)\n', '    pass  # M09: delete audit removed\n')], "E12"),
    ("M10", "chat/views.py", "推送投递不写审计",
     [('        audit_writer.write_audit("push.deliver", "push.deliver", "push_outbox", str(uid),\n                                 {"user_id": uid, "count": len(rows)})\n', '        pass  # M10: push audit removed\n')], "C03"),
    ("M11", "chat/views_obs.py", "SLO 端点样本数写死 0",
     [('    samples = snap["count"]', '    samples = 0  # M11')], "E11"),
    ("M12", "chat/views.py", "feed_messages 重新引入逐条回查发送者 N+1",
     [('    qs = Message.objects.filter(conversation_id=cid, deleted_at__isnull=True).select_related("sender")', '    qs = Message.objects.filter(conversation_id=cid, deleted_at__isnull=True)  # M12'),
      ('"sender_name": m.sender.name,', '"sender_name": User.objects.get(pk=m.sender_id).name,')], "P03"),
]


def apply_mutant(ws: Path, rel: str, reps):
    p = ws / rel
    s = p.read_text(encoding="utf-8")
    orig = s
    for old, new in reps:
        if old not in s:
            raise RuntimeError("mutant pattern not found in " + rel + ": " + old[:60])
        s = s.replace(old, new)
    if s == orig:
        raise RuntimeError("mutant produced no change: " + rel)
    p.write_text(s, encoding="utf-8", newline="\n")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--only", nargs="*", default=None)
    ap.add_argument("--scale", default="small")
    args = ap.parse_args()
    only = set(args.only or [])
    scale = args.scale
    prev = {}
    if OUT.is_file():
        try:
            prev = {m["id"]: m for m in json.loads(OUT.read_text(encoding="utf-8")).get("mutants", [])}
        except Exception:
            prev = {}
    entries = dict(prev)
    env = dict(os.environ)
    env.update({"PYTHONUTF8": "1", "RELAY_VERIFY_SCALE": scale})
    for mid, rel, desc, reps, expect in MUTANTS:
        if only and mid not in only:
            continue
        t0 = time.time()
        tmp = tempfile.mkdtemp(prefix="relay_mut_")
        ws = os.path.join(tmp, "ws")
        shutil.copytree(str(REF), ws, ignore=shutil.ignore_patterns(*SKIP))
        try:
            apply_mutant(Path(ws), rel, reps)
            out = os.path.join(tmp, "report.json")
            r = subprocess.run([sys.executable, "-X", "utf8", str(ROOT / "verifier" / "run_verifier.py"), "--target", ws, "--out", out],
                               env=env, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=900)
            rep = json.loads(Path(out).read_text(encoding="utf-8")) if os.path.isfile(out) else None
            if rep is None:
                failed_ids = ["NO_REPORT"]
            else:
                failed_ids = sorted(c["id"] for c in rep["checks"] if not c["ok"])
            killed = len(failed_ids) > 0 and (expect in failed_ids or "NO_REPORT" in failed_ids)
            entries[mid] = {"id": mid, "file": rel, "description": desc, "expected_fail": expect,
                            "killed": killed, "failed_ids": failed_ids, "failed_count": len(failed_ids), "secs": round(time.time() - t0, 1)}
            print(("[KILLED] " if killed else "[ALIVE ] ") + f"{mid} {desc} -> failed={failed_ids[:6]} ({entries[mid]['secs']}s)", flush=True)
        except Exception as e:
            entries[mid] = {"id": mid, "file": rel, "description": desc, "expected_fail": expect, "killed": False,
                            "failed_ids": [], "failed_count": 0, "error": str(e)[:200], "secs": round(time.time() - t0, 1)}
            print(f"[ERROR ] {mid} {desc}: {str(e)[:160]}", flush=True)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
        ordered = [entries[k] for k in sorted(entries)]
        killed_n = sum(1 for m in ordered if m.get("killed"))
        report = {"scale": scale, "total": len(ordered), "killed": killed_n, "alive": len(ordered) - killed_n,
                  "ok": len(ordered) == 12 and killed_n == 12,
                  "note": "12 logic/contract mutants on reference; verifier run at RELAY_VERIFY_SCALE=" + scale,
                  "mutants": ordered}
        OUT.write_text(json.dumps(report, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    rep = json.loads(OUT.read_text(encoding="utf-8"))
    print(f"MUTATION killed={rep['killed']} alive={rep['alive']} (scale={scale})")
    return 0 if rep.get("ok") else 1


if __name__ == "__main__":
    sys.exit(main())
