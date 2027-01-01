# -*- coding: utf-8 -*-
import json, os, subprocess, sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
PKG = HERE.parents[1]
PY = sys.executable


def read(rel):
    p = PKG / rel
    return p.read_text(encoding="utf-8", errors="replace") if p.is_file() else ""


def exists(rel):
    return (PKG / rel).exists()


def env_with_db():
    e = dict(os.environ)
    e.setdefault("PYTHONUTF8", "1")
    e.setdefault("RELAY_DB_HOST", "127.0.0.1")
    e.setdefault("RELAY_DB_PORT", "54330")
    e.setdefault("RELAY_DB_USER", "postgres")
    e.setdefault("RELAY_DB_PASSWORD", "")
    e.setdefault("RELAY_SECRET_KEY", "checkpoint-only-secret")
    e.setdefault("RELAY_DEBUG", "0")
    e["RELAY_DB_NAME"] = e.get("RELAY_CKPT_DB", "relay_ckpt_%d" % os.getpid())
    return e


def run(cmd, cwd=None, timeout=300, env=None):
    return subprocess.run(cmd, cwd=str(cwd or PKG), env=env or env_with_db(), capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout)


def finish(cid, name, ok, details):
    print(json.dumps({"id": cid, "name": name, "ok": bool(ok), "details": details}, ensure_ascii=False))
    print(("[%s] %s" % (cid, "PASS" if ok else "FAIL")))
    sys.exit(0 if ok else 1)
