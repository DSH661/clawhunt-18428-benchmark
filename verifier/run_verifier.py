#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Independent black-box verifier for #18428 《Relay 即时通讯可观测性建设》 (56 checks in 6 groups).

Usage:
    python verifier/run_verifier.py --target solution/reference --out verifier/report.json
    python verifier/run_verifier.py --target task/initial       --out verifier/starter-report.json
Env:
    RELAY_DB_HOST (127.0.0.1) RELAY_DB_PORT (54330) RELAY_DB_USER (postgres) RELAY_DB_PASSWORD ('')
    RELAY_VERIFY_SCALE = full (default: 5000 users / 3000 convs / 300000 messages) | small (300/200/20000)
The verifier never imports target code: it copies the target workspace to a temp dir, creates a
throw-away PostgreSQL database, runs `manage.py migrate`, `scripts/seed.py`, starts the target's own
`runserver`, and checks only through HTTP, its own psycopg connection, PostgreSQL catalogs/EXPLAIN
and the target server's stdout log.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import random
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import psycopg

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import oracle  # noqa: E402

POLICY = "b4-relay-observability-18428-v1"
PY = sys.executable
JUNK = ("__pycache__", "*.pyc", "*.pyo", ".pytest_cache", ".git", ".work", "media", "node_modules")
METRICS_TOKEN = "verifier-metrics-token-18428"
UUID_RE = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")
EXPECTED = ([f"G{i:02d}" for i in range(1, 13)] + [f"P{i:02d}" for i in range(1, 13)] + [f"E{i:02d}" for i in range(1, 13)] +
            [f"C{i:02d}" for i in range(1, 7)] + [f"R{i:02d}" for i in range(1, 9)] + [f"S{i:02d}" for i in range(1, 7)])
FAMILIES = ("relay_requests_total", "relay_messages_sent_total", "relay_push_delivered_total", "relay_heartbeats_total",
            "relay_request_duration_seconds", "relay_push_queue_depth", "relay_online_users")
INTERNAL_FAMILY = "relay_app_request_duration_seconds_internal"
EXPECTED_COUNTS = {"full": (5000, 3000, 12338, 300000, 2869, 5000, 120),
                   "small": (300, 200, 400, 20000, 348, 300, 30)}


def log(msg):
    print("[%s] %s" % (time.strftime("%H:%M:%S"), msg), flush=True)


def free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


def pct(vals, p):
    if not vals:
        return None
    s = sorted(vals)
    k = min(len(s) - 1, int(round((p / 100.0) * (len(s) - 1))))
    return round(s[k], 2)


def median(vals):
    if not vals:
        return None
    s = sorted(vals)
    return s[len(s) // 2]


def http(method, url, body=None, timeout=30, headers=None):
    data = None
    h = {"Accept": "application/json"}
    h.update(headers or {})
    if body is not None:
        data = json.dumps(body).encode("utf-8") if not isinstance(body, (bytes, str)) else (body.encode("utf-8") if isinstance(body, str) else body)
        h["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, method=method, headers=h)
    t0 = time.perf_counter()
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            raw = r.read()
            ms = (time.perf_counter() - t0) * 1000.0
            hdrs = {k.lower(): v for k, v in r.headers.items()}
            try:
                return r.status, json.loads(raw.decode("utf-8")), ms, hdrs
            except Exception:
                return r.status, raw.decode("utf-8", "replace"), ms, hdrs
    except urllib.error.HTTPError as e:
        raw = e.read()
        ms = (time.perf_counter() - t0) * 1000.0
        hdrs = {k.lower(): v for k, v in e.headers.items()}
        try:
            return e.code, json.loads(raw.decode("utf-8")), ms, hdrs
        except Exception:
            return e.code, raw.decode("utf-8", "replace"), ms, hdrs
    except Exception as e:
        return 0, {"transport_error": str(e)[:200]}, (time.perf_counter() - t0) * 1000.0, {}


def parse_prom(text):
    """Return (families, samples) from Prometheus text exposition format."""
    fams, samples = {}, {}
    for line in (text or "").splitlines():
        if line.startswith("# TYPE "):
            parts = line.split()
            if len(parts) >= 4:
                fams[parts[2]] = parts[3]
        elif line and not line.startswith("#"):
            m = re.match(r'^([a-zA-Z_:][a-zA-Z0-9_:]*)(\{[^}]*\})?\s+([-+0-9.eE]+|NaN|\+Inf|-Inf)$', line.strip())
            if m:
                samples[m.group(1) + (m.group(2) or "")] = float(m.group(3))
    return fams, samples


def sample(samples, name, **labels):
    """Lookup sample by metric name + optional label key/values (labels None = wildcard missing)."""
    for k, v in samples.items():
        if not k.startswith(name + "{") and k != name:
            continue
        if k == name and not labels:
            return v
        ok = True
        for lk, lv in labels.items():
            if ('%s="%s"' % (lk, lv)) not in k:
                ok = False
                break
        if ok:
            return v
    return None


def sum_prefix(samples, name):
    return sum(v for k, v in samples.items() if k == name or k.startswith(name + "{"))


def walk_plan(node, out):
    if isinstance(node, dict):
        if "Node Type" in node:
            out.append(node)
        for v in node.values():
            walk_plan(v, out)
    elif isinstance(node, list):
        for v in node:
            walk_plan(v, out)


def explain(cur, sql, params=None):
    cur.execute("EXPLAIN (FORMAT JSON) " + sql, params or [])
    row = cur.fetchone()
    plan = row[0]
    if isinstance(plan, str):
        plan = json.loads(plan)
    nodes = []
    walk_plan(plan, nodes)
    return nodes


class Verifier:
    def __init__(self, target, scale="full"):
        self.target = Path(target).resolve()
        self.scale = scale
        self.host = os.environ.get("RELAY_DB_HOST", "127.0.0.1")
        self.port = os.environ.get("RELAY_DB_PORT", "54330")
        self.user = os.environ.get("RELAY_DB_USER", "postgres")
        self.password = os.environ.get("RELAY_DB_PASSWORD", "")
        self.db = "relay_v_%d_%d" % (os.getpid(), random.randint(1000, 9999))
        self.tmp = None
        self.ws = None
        self.proc = None
        self.srv_log = None
        self.srv_log_path = None
        self.base = None
        self.http_port = None
        self.checks = []
        self.conn = None
        self.fx = None
        self.n_delete_ok = 0
        self.n_deliver_ok = 0
        self.secrets = []
        self.run_id = "%06x" % random.randint(0, 0xFFFFFF)

    # ---------------- infrastructure ----------------
    def add(self, cid, group, title, ok, evidence=""):
        self.checks.append({"id": cid, "group": group, "title": title, "ok": bool(ok), "evidence": str(evidence)[:320]})

    def env(self):
        e = dict(os.environ)
        e.update({
            "PYTHONUTF8": "1", "RELAY_DB_HOST": self.host, "RELAY_DB_PORT": str(self.port), "RELAY_DB_USER": self.user,
            "RELAY_DB_PASSWORD": self.password, "RELAY_DB_NAME": self.db,
            "RELAY_METRICS_TOKEN": METRICS_TOKEN,
            "RELAY_SECRET_KEY": "verifier-only-secret-key-not-for-production-0123456789",
            "RELAY_DEBUG": "0",
        })
        return e

    def run(self, cmd, cwd=None, timeout=300, env=None):
        return subprocess.run(cmd, cwd=str(cwd or self.ws), env=env or self.env(), capture_output=True, text=True,
                              encoding="utf-8", errors="replace", timeout=timeout)

    def admin_conn(self):
        dsn = "host=%s port=%s user=%s dbname=postgres" % (self.host, self.port, self.user)
        if self.password:
            dsn += " password=" + self.password
        return psycopg.connect(dsn, autocommit=True, connect_timeout=8)

    def dsn(self):
        s = "host=%s port=%s user=%s dbname=%s" % (self.host, self.port, self.user, self.db)
        if self.password:
            s += " password=" + self.password
        return s

    def setup(self):
        with self.admin_conn() as ac, ac.cursor() as cur:
            cur.execute("DROP DATABASE IF EXISTS %s WITH (FORCE)" % self.db)
            cur.execute("CREATE DATABASE %s" % self.db)
        self.tmp = tempfile.mkdtemp(prefix="relay_v_")
        self.ws = os.path.join(self.tmp, "ws")
        shutil.copytree(str(self.target), self.ws, ignore=shutil.ignore_patterns(*JUNK))
        r = self.run([PY, "-X", "utf8", "manage.py", "migrate", "--noinput"], timeout=300)
        if r.returncode != 0:
            raise RuntimeError("migrate failed rc=%s: %s" % (r.returncode, (r.stderr or r.stdout)[-400:]))
        seed_cmd = [PY, "-X", "utf8", "scripts/seed.py"] + (["--scale", "small"] if self.scale == "small" else [])
        t0 = time.time()
        r = self.run(seed_cmd, timeout=900)
        if r.returncode != 0:
            raise RuntimeError("seed failed rc=%s: %s" % (r.returncode, (r.stderr or r.stdout)[-400:]))
        self.seed_secs = round(time.time() - t0, 1)
        self.http_port = free_port()
        self.base = "http://127.0.0.1:%d" % self.http_port
        self.srv_log_path = os.path.join(self.tmp, "server.log")
        self.srv_log = open(self.srv_log_path, "wb")
        self.proc = subprocess.Popen([PY, "-X", "utf8", "manage.py", "runserver", "127.0.0.1:%d" % self.http_port, "--noreload"],
                                     cwd=self.ws, env=self.env(), stdout=self.srv_log, stderr=subprocess.STDOUT)
        ok = False
        for _ in range(100):
            st, _, _, _ = http("GET", self.base + "/healthz", timeout=3)
            if st in (200, 503):
                ok = True
                break
            time.sleep(0.3)
        if not ok:
            raise RuntimeError("runserver did not become ready")
        self.conn = psycopg.connect(self.dsn(), autocommit=True)
        with self.conn.cursor() as cur:
            self.fx = oracle.pick_fixtures(cur)

    def teardown(self):
        try:
            if self.conn:
                self.conn.close()
        except Exception:
            pass
        try:
            if self.proc:
                self.proc.terminate()
                try:
                    self.proc.wait(timeout=5)
                except Exception:
                    self.proc.kill()
        except Exception:
            pass
        try:
            if self.srv_log:
                self.srv_log.close()
        except Exception:
            pass
        try:
            with self.admin_conn() as ac, ac.cursor() as cur:
                cur.execute("DROP DATABASE IF EXISTS %s WITH (FORCE)" % self.db)
        except Exception:
            pass
        if os.environ.get("RELAY_VERIFY_KEEP"):
            return
        try:
            shutil.rmtree(self.tmp, ignore_errors=True)
        except Exception:
            pass

    # ---------------- helpers ----------------
    def cur(self):
        return self.conn.cursor()

    def q1(self, sql, params=()):
        with self.cur() as cur:
            cur.execute(sql, params)
            row = cur.fetchone()
            return row[0] if row else None

    def qall(self, sql, params=()):
        with self.cur() as cur:
            cur.execute(sql, params)
            return cur.fetchall()

    def tok(self, uid):
        return self.q1("SELECT api_token FROM chat_users WHERE id = %s", [uid])

    def getj(self, path, headers=None):
        return http("GET", self.base + path, headers=headers)

    def postj(self, path, body, headers=None):
        return http("POST", self.base + path, body, headers=headers)

    def delj(self, path, headers=None):
        return http("DELETE", self.base + path, headers=headers)

    def xact(self):
        return int(self.q1("SELECT xact_commit FROM pg_stat_database WHERE datname = %s", [self.db]))

    def scrape(self):
        st, body, ms, h = self.getj("/metrics", headers={"X-Metrics-Token": METRICS_TOKEN})
        if st != 200 or not isinstance(body, str):
            return {}, {}, st
        fams, samples = parse_prom(body)
        return fams, samples, st

    def safe_qall(self, sql, params=()):
        try:
            return self.qall(sql, params)
        except Exception:
            return []

    def read_log_text(self):
        try:
            return Path(self.srv_log_path).read_text(encoding="utf-8", errors="replace")
        except Exception:
            return ""

    def json_logs(self):
        out = []
        for line in self.read_log_text().splitlines():
            line = line.strip()
            if line.startswith("{") and line.endswith("}"):
                try:
                    out.append(json.loads(line))
                except Exception:
                    pass
        return out

    def wait_log(self, pred, timeout=4.0):
        t0 = time.time()
        while time.time() - t0 <= timeout:
            hits = [j for j in self.json_logs() if pred(j)]
            if hits:
                return hits
            time.sleep(0.15)
        return []

    def members_of(self, cid):
        return [int(r[0]) for r in self.qall("SELECT user_id FROM chat_members WHERE conversation_id = %s ORDER BY user_id", [cid])]

    def set_stale(self, uid):
        with self.cur() as cur:
            cur.execute("UPDATE chat_presence SET last_heartbeat_at = now() - interval '2 hours' WHERE user_id = %s", [uid])

    def set_offline_members(self, cid, sender_uid):
        with self.cur() as cur:
            cur.execute("UPDATE chat_presence SET last_heartbeat_at = now() - interval '2 hours' WHERE user_id IN "
                        "(SELECT user_id FROM chat_members WHERE conversation_id = %s AND user_id <> %s)", [cid, sender_uid])

    def measure(self, method, path, body=None, samples=3, warm=1, timeout=25, expect=200):
        lats, deltas, errs = [], [], 0
        for i in range(warm + samples):
            x0 = self.xact()
            st, b, ms, h = http(method, self.base + path, body, timeout=timeout)
            x1 = self.xact()
            if i >= warm:
                lats.append(ms)
                deltas.append(x1 - x0)
                if st != expect:
                    errs += 1
        return {"p50_ms": pct(lats, 50), "p95_ms": pct(lats, 95), "max_ms": round(max(lats), 2) if lats else None,
                "xact_med": median(deltas), "xact_max": max(deltas) if deltas else None, "errors": errs, "samples": len(lats)}

    # ---------------- group G: functional truth vs independent oracle ----------------
    def group_G(self):
        fx = self.fx
        heavy, light, none = fx["heavy"], fx["light"], fx["none"]
        tok_h, tok_l, tok_n = fx["tok_heavy"], fx["tok_light"], fx["tok_none"]
        with self.cur() as cur:
            counts = oracle.exp_counts(cur)
        exp_counts = EXPECTED_COUNTS[self.scale]
        self.add("G01", "G", "Seeded data counts exact (users/convs/members/messages/cursors/presence/outbox)", counts == exp_counts,
                 "counts=%s" % (counts,))
        with self.cur() as cur:
            exp_h = oracle.exp_conversations(cur, heavy)
        st, body, ms, h = self.getj("/api/v1/conversations?token=" + tok_h)
        self.add("G02", "G", "Conversations list for heavy user matches independent SQL oracle exactly (order/fields/unread/members)",
                 st == 200 and body == exp_h, "status=%s convs=%s/%s" % (st, len(body.get("conversations", [])) if isinstance(body, dict) else "?", len(exp_h["conversations"])))
        with self.cur() as cur:
            exp_l = oracle.exp_conversations(cur, light)
        st, body, ms, h = self.getj("/api/v1/conversations?token=" + tok_l)
        self.add("G03", "G", "Conversations list for light user matches oracle (unread_count/last_message/members_count)",
                 st == 200 and body == exp_l, "status=%s convs=%d" % (st, len(exp_l["conversations"])))
        st, body, ms, h = self.getj("/api/v1/conversations?token=" + tok_n)
        self.add("G04", "G", "Conversations list for user with no memberships returns {\"conversations\": []}",
                 st == 200 and body == {"conversations": []}, "status=%s body=%s" % (st, str(body)[:80]))
        with self.cur() as cur:
            exp_f = oracle.exp_feed(cur, fx["main_cid"], None, 50)
        st, body, ms, h = self.getj("/api/v1/conversations/%d/messages?token=%s" % (fx["main_cid"], tok_h))
        self.add("G05", "G", "Feed default page (desc id, limit 50) matches oracle (ids/content/sender_name/next_before_id)",
                 st == 200 and body == exp_f, "status=%s got=%s exp=%s" % (st, len(body.get("messages", [])) if isinstance(body, dict) else "?", len(exp_f["messages"])))
        with self.cur() as cur:
            mid = exp_f["messages"][10]["id"]
            exp_b = oracle.exp_feed(cur, fx["main_cid"], mid, 7)
            exp_cap = oracle.exp_feed(cur, fx["main_cid"], None, 100)
        st1, b1, _, _ = self.getj("/api/v1/conversations/%d/messages?token=%s&limit=7&before_id=%d" % (fx["main_cid"], tok_h, mid))
        st2, b2, _, _ = self.getj("/api/v1/conversations/%d/messages?token=%s&limit=500" % (fx["main_cid"], tok_h))
        self.add("G06", "G", "Feed pagination: before_id cursor + limit=500 capped at 100 matches oracle",
                 st1 == 200 and b1 == exp_b and st2 == 200 and b2 == exp_cap, "before_eq=%s cap_eq=%s" % (b1 == exp_b, b2 == exp_cap))
        # G07 send message persists + enqueues push for offline members only
        dm = fx["dm_cid"]
        others = [u for u in self.members_of(dm) if u != heavy]
        self.set_offline_members(dm, heavy)
        content = "g07-%s" % self.run_id
        self.secrets.append(content)
        st, body, ms, h = self.postj("/api/v1/messages?token=" + tok_h, {"conversation_id": dm, "content": content})
        ok = st == 200 and isinstance(body, dict) and (body.get("message") or {}).get("content") == content
        mid = (body.get("message") or {}).get("id") if isinstance(body, dict) else None
        if ok and mid:
            row = self.qall("SELECT conversation_id, sender_id, content, created_at FROM chat_messages WHERE id = %s", [mid])
            ok = (len(row) == 1 and int(row[0][0]) == dm and int(row[0][1]) == heavy and row[0][2] == content
                  and body["message"]["created_at"] == oracle.iso(row[0][3]))
            exp_enq = sorted(others)
            enq = sorted(body.get("enqueued_push_for") or [])
            rows = self.qall("SELECT user_id, message_id, trace_context FROM chat_push_outbox WHERE message_id = %s ORDER BY user_id", [mid])
            ok = ok and enq == exp_enq and sorted(int(r[0]) for r in rows) == exp_enq and all(int(r[1]) == mid for r in rows)
        self.add("G07", "G", "POST /api/v1/messages persists exact row, enqueues push rows for every offline member, response matches",
                 ok, "status=%s mid=%s enq=%s" % (st, mid, body.get("enqueued_push_for") if isinstance(body, dict) else "?"))
        # G08 mark_read
        max_id = int(self.q1("SELECT max(id) FROM chat_messages WHERE conversation_id = %s AND deleted_at IS NULL", [fx["main_cid"]]))
        prev = self.q1("SELECT last_read_message_id FROM chat_read_cursors WHERE conversation_id = %s AND user_id = %s", [fx["main_cid"], heavy])
        prev = int(prev) if prev is not None else 0
        st, body, ms, h = self.postj("/api/v1/read?token=" + tok_h, {"conversation_id": fx["main_cid"], "up_to_message_id": max_id})
        exp_cursor = max(prev, max_id)
        exp_rem = int(self.q1("SELECT count(*) FROM chat_messages WHERE conversation_id = %s AND deleted_at IS NULL AND id > %s", [fx["main_cid"], exp_cursor]))
        ok = (st == 200 and body.get("updated") is True and body.get("last_read_message_id") == exp_cursor
              and body.get("unread_count_remaining") == exp_rem)
        st2, body2, _, _ = self.postj("/api/v1/read?token=" + tok_h, {"conversation_id": fx["main_cid"], "up_to_message_id": 1})
        ok = ok and st2 == 200 and body2.get("last_read_message_id") == exp_cursor and body2.get("unread_count_remaining") == exp_rem
        self.add("G08", "G", "POST /api/v1/read advances cursor monotonically and unread_count_remaining equals SQL truth",
                 ok, "status=%s cursor=%s exp=%s rem=%s exp=%s" % (st, body.get("last_read_message_id") if isinstance(body, dict) else "?", exp_cursor, body.get("unread_count_remaining") if isinstance(body, dict) else "?", exp_rem))
        # G09 presence
        st, body, ms, h = self.postj("/api/v1/presence?token=" + tok_l, {})
        ok = st == 200 and body.get("user_id") == light and body.get("online") is True
        st2, body2, _, _ = self.getj("/api/v1/presence/%d" % light)
        ok = ok and st2 == 200 and body2.get("online") is True and body2.get("last_heartbeat_at") == body.get("last_heartbeat_at")
        self.set_stale(fx["none"])
        st3, body3, _, _ = self.getj("/api/v1/presence/%d" % fx["none"])
        ok = ok and st3 == 200 and body3.get("online") is False
        st4, body4, _, _ = self.getj("/api/v1/presence/987654321")
        ok = ok and st4 == 200 and body4 == {"user_id": 987654321, "online": False, "last_heartbeat_at": None}
        self.add("G09", "G", "Presence heartbeat marks online; stale heartbeat offline; unknown user shape matches",
                 ok, "beat=%s get=%s stale=%s unknown=%s" % (st, st2, st3, st4))
        # G10 push deliver
        target = int(self.q1("SELECT user_id FROM chat_push_outbox WHERE delivered_at IS NULL GROUP BY user_id ORDER BY count(*) DESC, user_id LIMIT 1"))
        pending = self.qall("SELECT id, message_id, trace_context FROM chat_push_outbox WHERE user_id = %s AND delivered_at IS NULL ORDER BY id", [target])
        st, body, ms, h = self.postj("/api/v1/push/deliver", {"user_id": target, "limit": 2})
        first2 = pending[:2]
        exp_items = [{"id": int(r[0]), "message_id": int(r[1]), "trace_context": r[2]} for r in first2]
        rem = int(self.q1("SELECT count(*) FROM chat_push_outbox WHERE user_id = %s AND delivered_at IS NULL", [target]))
        ok = st == 200 and body.get("delivered") == exp_items and body.get("remaining") == rem and rem == len(pending) - len(first2)
        st2, body2, _, _ = self.postj("/api/v1/push/deliver", {"user_id": target, "limit": 1})
        exp_one = [{"id": int(r[0]), "message_id": int(r[1]), "trace_context": r[2]} for r in pending[2:3]]
        ok = ok and st2 == 200 and body2.get("delivered") == exp_one and body2.get("remaining") == rem - len(exp_one)
        self.n_deliver_ok += 1 if exp_items else 0
        self.n_deliver_ok += 1 if exp_one else 0
        self.add("G10", "G", "POST /api/v1/push/deliver drains up to limit rows, returns exact items + remaining; second call continues",
                 ok, "target=%s pending=%d delivered=%d rem=%s" % (target, len(pending), len(exp_items), body.get("remaining") if isinstance(body, dict) else "?"))
        # G11 delete
        content = "g11-%s" % self.run_id
        self.secrets.append(content)
        st, body, _, _ = self.postj("/api/v1/messages?token=" + tok_h, {"conversation_id": dm, "content": content})
        mid = (body.get("message") or {}).get("id") if isinstance(body, dict) else None
        ok = st == 200 and mid is not None
        st, body, _, _ = self.delj("/api/v1/messages/%s?token=%s" % (mid, tok_h))
        ok = ok and st == 200 and body == {"deleted": True, "id": mid} and not self.qall("SELECT 1 FROM chat_messages WHERE id = %s", [mid])
        if ok:
            self.n_delete_ok += 1
        content2 = "g11-stay-%s" % self.run_id
        st, body, _, _ = self.postj("/api/v1/messages?token=" + tok_h, {"conversation_id": dm, "content": content2})
        mid2 = (body.get("message") or {}).get("id") if isinstance(body, dict) else None
        st2, body2, _, _ = self.delj("/api/v1/messages/%s?token=%s" % (mid2, tok_l))
        st3, body3, _, _ = self.delj("/api/v1/messages/999999999?token=" + tok_h)
        ok = ok and st2 == 403 and bool(self.qall("SELECT 1 FROM chat_messages WHERE id = %s", [mid2])) and st3 == 404
        with self.cur() as cur:
            exp_feed = oracle.exp_feed(cur, dm, None, 50)
        st4, b4, _, h4 = self.getj("/api/v1/conversations/%d/messages?token=%s" % (dm, tok_h))
        ok = ok and st4 == 200 and b4 == exp_feed and all(m["id"] != mid for m in b4.get("messages", []))
        self.add("G11", "G", "DELETE message: sender removes row (feed matches oracle); non-sender 403; missing 404",
                 ok, "del=%s forbidden=%s missing=%s" % (st, st2, st3))
        # G12 no stale cache: fresh message visible in feed + conversations last_message vs oracle
        content = "g12-fresh-%s" % self.run_id
        st, body, _, _ = self.postj("/api/v1/messages?token=" + tok_h, {"conversation_id": dm, "content": content})
        mid = (body.get("message") or {}).get("id") if isinstance(body, dict) else None
        with self.cur() as cur:
            exp_feed = oracle.exp_feed(cur, dm, None, 5)
            exp_convs = oracle.exp_conversations(cur, heavy)
        st1, b1, _, _ = self.getj("/api/v1/conversations/%d/messages?token=%s&limit=5" % (dm, tok_h))
        st2, b2, _, _ = self.getj("/api/v1/conversations?token=" + tok_h)
        last_conv = next((c for c in exp_convs["conversations"] if c["id"] == dm), None)
        got_conv = next((c for c in (b2.get("conversations") or []) if c["id"] == dm), None) if isinstance(b2, dict) else None
        ok = (st == 200 and mid is not None and st1 == 200 and b1 == exp_feed and st2 == 200 and b2 == exp_convs
              and got_conv == last_conv and (got_conv or {}).get("last_message", {}).get("id") == mid)
        self.add("G12", "G", "New message immediately visible in feed and conversations.last_message (no stale cache; oracle match)",
                 ok, "send=%s feed_eq=%s convs_eq=%s" % (st, b1 == exp_feed, b2 == exp_convs))

    # ---------------- group P: performance & query budgets ----------------
    def group_P(self):
        fx = self.fx
        heavy, light = fx["heavy"], fx["light"]
        tok_h, tok_l = fx["tok_heavy"], fx["tok_light"]
        b = oracle.BUDGETS
        m_heavy = self.measure("GET", "/api/v1/conversations?token=" + tok_h, samples=3, warm=1, timeout=25)
        self.add("P01", "P", "Heavy-user conversations_list issues <= %d DB transactions (N+1 eliminated; baseline issues ~6000)" % b["convlist_heavy_xact"],
                 m_heavy["errors"] == 0 and m_heavy["xact_med"] <= b["convlist_heavy_xact"],
                 "xact_med=%s xact_max=%s status_errors=%d" % (m_heavy["xact_med"], m_heavy["xact_max"], m_heavy["errors"]))
        self.add("P02", "P", "Heavy-user conversations_list P95 <= %dms" % b["convlist_heavy_ms"],
                 m_heavy["errors"] == 0 and m_heavy["p95_ms"] is not None and m_heavy["p95_ms"] <= b["convlist_heavy_ms"],
                 "p50=%s p95=%s max=%s" % (m_heavy["p50_ms"], m_heavy["p95_ms"], m_heavy["max_ms"]))
        m_f50 = self.measure("GET", "/api/v1/conversations/%d/messages?token=%s&limit=50" % (fx["main_cid"], tok_h), samples=3, warm=1, timeout=25)
        self.add("P03", "P", "Feed limit=50 issues <= %d DB transactions (eager sender load; baseline issues ~55)" % b["feed50_xact"],
                 m_f50["errors"] == 0 and m_f50["xact_med"] <= b["feed50_xact"],
                 "xact_med=%s xact_max=%s" % (m_f50["xact_med"], m_f50["xact_max"]))
        self.add("P04", "P", "Feed limit=100 P95 <= %dms" % b["feed100_ms"],
                 m_f50["errors"] == 0 and m_f50["p95_ms"] is not None and m_f50["p95_ms"] <= b["feed100_ms"],
                 "p50=%s p95=%s max=%s" % (m_f50["p50_ms"], m_f50["p95_ms"], m_f50["max_ms"]))
        self.set_offline_members(fx["group_cid"], heavy)
        m_send = self.measure("POST", "/api/v1/messages?token=" + tok_h,
                              {"conversation_id": fx["group_cid"], "content": "p05-perf-" + self.run_id}, samples=3, warm=1, timeout=25)
        self.add("P05", "P", "POST message to heaviest group issues <= %d DB transactions (single presence lookup + bulk inserts)" % b["send_xact"],
                 m_send["errors"] == 0 and m_send["xact_med"] <= b["send_xact"],
                 "xact_med=%s xact_max=%s group=%d" % (m_send["xact_med"], m_send["xact_max"], len(self.members_of(fx["group_cid"]))))
        self.add("P06", "P", "POST message P95 <= %dms" % b["send_ms"],
                 m_send["errors"] == 0 and m_send["p95_ms"] is not None and m_send["p95_ms"] <= b["send_ms"],
                 "p50=%s p95=%s max=%s" % (m_send["p50_ms"], m_send["p95_ms"], m_send["max_ms"]))
        m_light = self.measure("GET", "/api/v1/conversations?token=" + tok_l, samples=3, warm=1, timeout=25)
        self.add("P07", "P", "Light-user conversations_list issues <= %d DB transactions (baseline issues 14 for 2 conversations)" % b["convlist_light_xact"],
                 m_light["errors"] == 0 and m_light["xact_med"] <= b["convlist_light_xact"],
                 "xact_med=%s xact_max=%s" % (m_light["xact_med"], m_light["xact_max"]))
        self.add("P08", "P", "Light-user conversations_list P95 <= %dms" % b["convlist_light_ms"],
                 m_light["errors"] == 0 and m_light["p95_ms"] is not None and m_light["p95_ms"] <= b["convlist_light_ms"],
                 "p50=%s p95=%s max=%s" % (m_light["p50_ms"], m_light["p95_ms"], m_light["max_ms"]))
        # P09/P10 concurrent mixed load
        mix = [
            ("GET", "/api/v1/conversations/%d/messages?token=%s&limit=50" % (fx["main_cid"], tok_h), None),
            ("POST", "/api/v1/presence?token=" + tok_l, {}),
            ("GET", "/api/v1/conversations?token=" + tok_l, None),
            ("POST", "/api/v1/read?token=" + tok_l, {"conversation_id": fx["light_cid"], "up_to_message_id": 1}),
            ("POST", "/api/v1/messages?token=" + tok_h, {"conversation_id": fx["dm_cid"], "content": "p09-conc"}),
            ("GET", "/healthz", None),
        ]
        res = []
        lock = threading.Lock()

        def worker(wid):
            for k in range(30):
                m, path, body = mix[(wid + k) % len(mix)]
                st, _, ms, _ = http(m, self.base + path, body, timeout=30)
                with lock:
                    res.append((st == 200, ms))

        t0 = time.time()
        with ThreadPoolExecutor(max_workers=8) as ex:
            list(ex.map(worker, range(8)))
        lat2 = [x[1] for x in res]
        errn = sum(1 for x in res if not x[0])
        p95c = pct(lat2, 95)
        self.add("P09", "P", "Concurrent mixed load (8 workers x 30 reqs = 240) error rate == 0", errn == 0 and len(res) == 240,
                 "requests=%d errors=%d secs=%.1f" % (len(res), errn, time.time() - t0))
        self.add("P10", "P", "Concurrent mixed load P95 <= %dms" % b["concurrent_p95_ms"],
                 p95c is not None and p95c <= b["concurrent_p95_ms"], "p50=%s p95=%s max=%s" % (pct(lat2, 50), p95c, round(max(lat2), 2)))
        m_f100 = self.measure("GET", "/api/v1/conversations/%d/messages?token=%s&limit=100" % (fx["main_cid"], tok_h), samples=3, warm=1, timeout=25)
        self.add("P11", "P", "Feed limit=100 issues <= %d DB transactions (baseline issues ~95)" % b["feed100_xact"],
                 m_f100["errors"] == 0 and m_f100["xact_med"] <= b["feed100_xact"],
                 "xact_med=%s xact_max=%s" % (m_f100["xact_med"], m_f100["xact_max"]))
        m_read = self.measure("POST", "/api/v1/read?token=" + tok_l, {"conversation_id": fx["light_cid"], "up_to_message_id": 1}, samples=3, warm=1, timeout=25)
        m_beat = self.measure("POST", "/api/v1/presence?token=" + tok_l, {}, samples=3, warm=1, timeout=25)
        ok = (m_read["errors"] == 0 and m_read["xact_med"] <= b["markread_xact"] and m_beat["errors"] == 0 and m_beat["xact_med"] <= b["presence_xact"])
        self.add("P12", "P", "Write endpoints stay lean: mark_read <= %d and presence beat <= %d DB transactions" % (b["markread_xact"], b["presence_xact"]),
                 ok, "read_xact=%s beat_xact=%s" % (m_read["xact_med"], m_beat["xact_med"]))

    # ---------------- group E: observability evidence ----------------
    def group_E(self):
        fx = self.fx
        heavy, light, none = fx["heavy"], fx["light"], fx["none"]
        tok_h, tok_l = fx["tok_heavy"], fx["tok_light"]
        dm = fx["dm_cid"]
        # E01 metrics token protection
        st0, b0, _, _ = self.getj("/metrics")
        st1, b1, _, _ = self.getj("/metrics", headers={"X-Metrics-Token": "wrong-token"})
        st2, b2, _, h2 = self.getj("/metrics", headers={"X-Metrics-Token": METRICS_TOKEN})
        ct = (h2.get("content-type") or "")
        self.add("E01", "E", "/metrics requires X-Metrics-Token: missing/wrong -> 401; valid token -> 200 Prometheus text",
                 st0 == 401 and st1 == 401 and st2 == 200 and isinstance(b2, str) and "# HELP" in b2 and "text/plain" in ct,
                 "no_token=%s wrong=%s valid=%s ct=%s" % (st0, st1, st2, ct[:30]))
        fams, samples = ({}, {})
        if isinstance(b2, str):
            fams, samples = parse_prom(b2)
        missing = [f for f in FAMILIES if f not in fams]
        hist_ok = all(any(k.startswith("relay_request_duration_seconds_" + suffix) for k in samples) for suffix in ("bucket", "sum", "count"))
        self.add("E02", "E", "/metrics exposes 7 public metric families with TYPE/HELP + histogram buckets; internal SLO histogram is NOT exposed",
                 not missing and hist_ok and INTERNAL_FAMILY not in (b2 or ""), "missing=%s hist=%s internal_leak=%s" % (missing, hist_ok, INTERNAL_FAMILY in (b2 or "")))
        # E03 counters move with real traffic
        f0, s0, st = self.scrape()
        n_send, n_beat = 3, 2
        ok = f0 is not None
        for i in range(n_send):
            stx, _, _, _ = self.postj("/api/v1/messages?token=" + tok_h, {"conversation_id": dm, "content": "e03-%s-%d" % (self.run_id, i)})
            ok = ok and stx == 200
        for i in range(n_beat):
            stx, _, _, _ = self.postj("/api/v1/presence?token=" + tok_l, {})
            ok = ok and stx == 200
        target = int(self.q1("SELECT user_id FROM chat_push_outbox WHERE delivered_at IS NULL GROUP BY user_id ORDER BY count(*) DESC, user_id LIMIT 1"))
        stx, bd, _, _ = self.postj("/api/v1/push/deliver", {"user_id": target, "limit": 1})
        k_del = len(bd.get("delivered") or []) if isinstance(bd, dict) else 0
        ok = ok and stx == 200 and k_del >= 1
        if k_del:
            self.n_deliver_ok += 1
        f1, s1, st = self.scrape()
        ok = ok and f1 is not None
        d_msg = (sample(s1, "relay_messages_sent_total", channel="dm") or 0) - (sample(s0, "relay_messages_sent_total", channel="dm") or 0)
        d_hb = (sample(s1, "relay_heartbeats_total") or 0) - (sample(s0, "relay_heartbeats_total") or 0)
        d_push = (sample(s1, "relay_push_delivered_total") or 0) - (sample(s0, "relay_push_delivered_total") or 0)
        d_post = (sample(s1, "relay_requests_total", method="POST", status="200") or 0) - (sample(s0, "relay_requests_total", method="POST", status="200") or 0)
        d_hist = (sample(s1, "relay_request_duration_seconds_count") or 0) - (sample(s0, "relay_request_duration_seconds_count") or 0)
        ok = ok and d_msg == n_send and d_hb == n_beat and d_push == k_del and d_post == n_send + n_beat + 1 and d_hist == n_send + n_beat + 1 + 1
        self.add("E03", "E", "Counters move with real traffic: messages_sent +3, heartbeats +2, push_delivered +K, requests{POST,200} +6, histogram count +7",
                 ok, "d_msg=%s d_hb=%s d_push=%s d_post=%s d_hist=%s" % (d_msg, d_hb, d_push, d_post, d_hist))
        # E04 gauges equal DB truth at scrape time
        users2 = [int(r[0]) for r in self.qall("SELECT id FROM chat_users WHERE id NOT IN (%s, %s) ORDER BY id LIMIT 2", [heavy, light])]
        ua, ub = users2[0], users2[1]
        self.set_stale(ua)
        self.set_stale(ub)
        f0, s0, _ = self.scrape()
        o0 = (sample(s0, "relay_online_users") if s0 else None)
        sql_o0 = oracle.exp_online_users(self.conn.cursor())
        self.postj("/api/v1/presence?token=" + self.tok(ua), {})
        sql_o1 = oracle.exp_online_users(self.conn.cursor())
        f1, s1, _ = self.scrape()
        o1 = (sample(s1, "relay_online_users") if s1 else None)
        self.set_offline_members(dm, heavy)
        q_before = oracle.exp_queue_depth(self.conn.cursor())
        self.postj("/api/v1/messages?token=" + tok_h, {"conversation_id": dm, "content": "e04-%s" % self.run_id})
        q_after = oracle.exp_queue_depth(self.conn.cursor())
        f2, s2, _ = self.scrape()
        q_gauge = (sample(s2, "relay_push_queue_depth") if s2 else None)
        ok = (o0 is not None and o1 is not None and o0 == sql_o0 and o1 == sql_o1 and o1 == o0 + 1
              and q_gauge == q_after and q_after == q_before + 1)
        self.add("E04", "E", "Gauges equal live DB truth: relay_online_users (+1 after heartbeat) and relay_push_queue_depth (+1 after offline enqueue)",
                 ok, "online %s->%s sql %s->%s; queue sql %s->%s gauge=%s" % (o0, o1, sql_o0, sql_o1, q_before, q_after, q_gauge))
        # E05 healthz dependency-aware body
        q_now = oracle.exp_queue_depth(self.conn.cursor())
        st, body, ms, h = self.getj("/healthz")
        ok = False
        if st == 200 and isinstance(body, dict):
            chk = body.get("checks") or {}
            dbc = chk.get("db") or {}
            qc = chk.get("queue") or {}
            ok = (body.get("status") == "ok" and body.get("db") == "ok" and body.get("queue_depth") == q_now
                  and dbc.get("ok") is True and isinstance(dbc.get("latency_ms"), (int, float))
                  and qc.get("ok") is True and qc.get("depth") == q_now and qc.get("max") == 1000)
        self.add("E05", "E", "/healthz returns dependency-aware JSON: db SELECT latency, queue_depth == SQL truth, queue max 1000",
                 ok, "status=%s body=%s" % (st, json.dumps(body, ensure_ascii=False)[:180] if isinstance(body, dict) else str(body)[:100]))
        # E06 healthz 503 when DB unavailable (second instance pointed at a closed port)
        port2 = free_port()
        dead_port = free_port()
        while dead_port == port2:
            dead_port = free_port()
        env2 = self.env()
        env2["RELAY_DB_PORT"] = str(dead_port)
        base2 = "http://127.0.0.1:%d" % port2
        wsgi_helper = os.path.join(self.tmp, "wsgi_serve.py")
        Path(wsgi_helper).write_text(
            "import os, sys\n"
            "sys.path.insert(0, os.getcwd())\n"
            "os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'relay_site.settings')\n"
            "from wsgiref.simple_server import make_server\n"
            "from relay_site.wsgi import application\n"
            "make_server('127.0.0.1', int(sys.argv[1]), application).serve_forever()\n", encoding="utf-8")
        log2 = open(os.path.join(self.tmp, "server_deaddb.log"), "wb")
        proc2 = subprocess.Popen([PY, "-X", "utf8", wsgi_helper, str(port2)],
                                 cwd=self.ws, env=env2, stdout=log2, stderr=subprocess.STDOUT)
        st_d, body_d = 0, None
        try:
            deadline = time.time() + 25
            while time.time() < deadline:
                st_d, body_d, _, _ = http("GET", base2 + "/healthz", timeout=5)
                if st_d in (200, 503):
                    break
                time.sleep(0.3)
        finally:
            proc2.terminate()
            try:
                proc2.wait(timeout=5)
            except Exception:
                proc2.kill()
            log2.close()
        ok = (st_d == 503 and isinstance(body_d, dict) and body_d.get("status") == "degraded" and body_d.get("db") == "error"
              and ((body_d.get("checks") or {}).get("db") or {}).get("ok") is False)
        self.add("E06", "E", "/healthz returns 503 degraded db=error when PostgreSQL is unreachable (real dependency probe, not static 200)",
                 ok, "status=%s body=%s" % (st_d, json.dumps(body_d, ensure_ascii=False)[:160] if isinstance(body_d, dict) else str(body_d)[:100]))
        # E07 healthz 503 when push backlog >= 1000
        marker = '{"seed":"verifier-backlog"}'
        st_hi, body_hi, st_lo, body_lo = 0, None, 0, None
        try:
            with self.cur() as cur:
                cur.execute("INSERT INTO chat_push_outbox (user_id, message_id, trace_context, created_at) "
                            "SELECT 1, 1, %s, now() FROM generate_series(1, 1000)", [marker])
            q_hi = oracle.exp_queue_depth(self.conn.cursor())
            st_hi, body_hi, _, _ = self.getj("/healthz")
        finally:
            with self.cur() as cur:
                cur.execute("DELETE FROM chat_push_outbox WHERE trace_context = %s", [marker])
        st_lo, body_lo, _, _ = self.getj("/healthz")
        ok = False
        if isinstance(body_hi, dict) and isinstance(body_lo, dict):
            qc = (body_hi.get("checks") or {}).get("queue") or {}
            ok = (st_hi == 503 and body_hi.get("status") == "degraded" and qc.get("ok") is False and (body_hi.get("queue_depth") or 0) >= 1000
                  and q_hi >= 1000 and st_lo == 200 and body_lo.get("status") == "ok")
        self.add("E07", "E", "/healthz 503 degraded when push backlog >= 1000 (rows really inserted); recovers to 200 after drain",
                 ok, "backlog: status=%s depth=%s queue_ok=%s; after=%s" % (st_hi, body_hi.get("queue_depth") if isinstance(body_hi, dict) else "?", (body_hi.get("checks", {}).get("queue", {}).get("ok") if isinstance(body_hi, dict) else "?"), st_lo))
        # E08 structured JSON request logs + correlation with one concrete request
        trace = "trace-e08-%s" % self.run_id
        st, body, ms, h = self.getj("/healthz", headers={"X-Trace-Id": trace})
        rid = h.get("x-request-id")
        hits = self.wait_log(lambda j: j.get("trace_id") == trace and j.get("logger") == "relay.request")
        ok = st == 200 and bool(rid) and len(hits) >= 1
        if ok:
            j = hits[-1]
            req = {"ts", "level", "logger", "msg", "request_id", "trace_id", "method", "path", "status", "duration_ms"}
            ok = (req <= set(j.keys()) and j.get("request_id") == rid and j.get("method") == "GET" and j.get("path") == "/healthz"
                  and j.get("status") == 200 and isinstance(j.get("duration_ms"), (int, float)) and isinstance(j.get("msg"), str) and j.get("msg"))
        logs = self.json_logs()
        rq = [j for j in logs if j.get("logger") == "relay.request"]
        req_keys = {"ts", "level", "logger", "msg", "request_id", "trace_id", "method", "path", "status", "duration_ms"}
        all_ok = len(rq) >= 10 and all(req_keys <= set(j.keys()) for j in rq)
        self.add("E08", "E", "Server log lines are single-line JSON with ts/level/logger/msg; relay.request carries request_id/trace_id/method/path/status/duration_ms",
                 ok and all_ok, "trace_hit=%s rid=%s json_request_lines=%d" % (bool(hits), rid, len(rq)))
        # E09 request/trace id propagation on responses and logs
        trace9 = "trace-e09-%s" % self.run_id
        st, body, ms, h = self.getj("/api/v1/conversations?token=" + tok_l, headers={"X-Trace-Id": trace9})
        rid9 = h.get("x-request-id") or ""
        tr9 = h.get("x-trace-id") or ""
        hits9 = self.wait_log(lambda j: j.get("trace_id") == trace9 and j.get("logger") == "relay.request")
        ok = (st == 200 and bool(UUID_RE.match(rid9)) and tr9 == trace9 and len(hits9) >= 1
              and hits9[-1].get("request_id") == rid9 and "/api/v1/conversations" in hits9[-1].get("path", "")
              and hits9[-1].get("status") == 200)
        st2, b2, _, h2 = self.getj("/healthz")
        rid2, tr2 = h2.get("x-request-id") or "", h2.get("x-trace-id") or ""
        hits2 = self.wait_log(lambda j: j.get("request_id") == rid2 and j.get("logger") == "relay.request") if rid2 else []
        st3, b3, _, h3 = self.getj("/api/v1/conversations?token=deadbeef", headers={"X-Trace-Id": "trace-e09-401-" + self.run_id})
        ok = (ok and st2 == 200 and bool(UUID_RE.match(rid2)) and tr2 == rid2 and len(hits2) >= 1 and hits2[-1].get("trace_id") == rid2
              and st3 == 401 and h3.get("x-trace-id") == "trace-e09-401-" + self.run_id and bool(h3.get("x-request-id")))
        self.add("E09", "E", "X-Request-Id (uuid4) + X-Trace-Id propagation: echo client trace, default trace==request id, also on 401; logs carry same ids",
                 ok, "rid=%s trace=%s fallback=%s/%s 401_headers=%s" % (rid9, tr9, rid2, tr2, bool(h3.get("x-request-id"))))
        # E10 trace context propagated from request -> push outbox -> push deliver (no client header: middleware id used)
        self.set_offline_members(dm, heavy)
        target = [u for u in self.members_of(dm) if u != heavy][0]
        content = "e10-%s" % self.run_id
        st, body, ms, h = self.postj("/api/v1/messages?token=" + tok_h, {"conversation_id": dm, "content": content})
        rid10, tr10 = h.get("x-request-id") or "", h.get("x-trace-id") or ""
        mid10 = (body.get("message") or {}).get("id") if isinstance(body, dict) else None
        ok = st == 200 and mid10 is not None and bool(UUID_RE.match(rid10)) and tr10 == rid10 and target in (body.get("enqueued_push_for") or [])
        tc = None
        if ok:
            row = self.qall("SELECT trace_context FROM chat_push_outbox WHERE message_id = %s AND user_id = %s", [mid10, target])
            try:
                tc = json.loads(row[0][0]) if row else None
            except Exception:
                tc = None
            ok = isinstance(tc, dict) and tc.get("trace_id") == tr10 and tc.get("span") == "send_message"
        st_dv, bd, _, _ = self.postj("/api/v1/push/deliver", {"user_id": target, "limit": 100}, headers={"X-Trace-Id": "trace-e10-deliver-" + self.run_id})
        delivered_item = None
        if isinstance(bd, dict):
            delivered_item = next((x for x in bd.get("delivered", []) if x.get("message_id") == mid10), None)
        if delivered_item and tc:
            self.n_deliver_ok += 1
            try:
                tc2 = json.loads(delivered_item.get("trace_context") or "{}")
            except Exception:
                tc2 = {}
            ok = ok and tc2.get("trace_id") == tr10
        else:
            ok = False
        hits10 = self.wait_log(lambda j: j.get("request_id") == rid10 and j.get("logger") == "relay.request") if rid10 else []
        ok = ok and len(hits10) >= 1 and hits10[-1].get("trace_id") == tr10
        self.add("E10", "E", "Trace context propagates request -> chat_push_outbox.trace_context -> push/deliver payload with the same trace_id",
                 ok, "trace=%s outbox=%s delivered=%s" % (tr10, json.dumps(tc, ensure_ascii=False)[:80] if tc else None, bool(delivered_item)))
        # E11 internal SLO endpoint
        st, b0, _, _ = self.getj("/api/v1/internal/slo")
        ok = st == 200 and isinstance(b0, dict) and b0.get("objective_p50_ms") == 150 and b0.get("objective_p99_ms") == 500
        if ok:
            s_before = b0.get("samples")
            for i in range(5):
                stx, _, _, _ = self.getj("/api/v1/conversations?token=" + tok_l)
                ok = ok and stx == 200
            stx, _, _, _ = self.getj("/healthz")
            st2, b1, _, _ = self.getj("/api/v1/internal/slo")
            ok = ok and st2 == 200 and isinstance(b1, dict)
            if ok:
                need = {"window_seconds", "samples", "p50_ms", "p95_ms", "p99_ms", "objective_p50_ms", "objective_p99_ms", "slo_met", "generated_at"}
                ok = (need <= set(b1.keys()) and isinstance(b1.get("samples"), int) and b1["samples"] >= s_before + 5
                      and 0 <= b1["p50_ms"] <= b1["p95_ms"] <= b1["p99_ms"]
                      and b1.get("slo_met") == (b1["p50_ms"] <= 150 and b1["p99_ms"] <= 500)
                      and isinstance(b1.get("generated_at"), str) and b1["generated_at"].endswith("Z"))
                ev = "samples %s->%s p50=%s p95=%s p99=%s slo_met=%s" % (s_before, b1.get("samples"), b1.get("p50_ms"), b1.get("p95_ms"), b1.get("p99_ms"), b1.get("slo_met"))
            else:
                ev = "second call status=%s" % st2
        else:
            ev = "status=%s body=%s" % (st, json.dumps(b0, ensure_ascii=False)[:100] if isinstance(b0, dict) else str(b0)[:100])
        self.add("E11", "E", "GET /api/v1/internal/slo returns latency quantiles/objective/slo_met; samples increases after real requests", ok, ev)
        # E12 audit table + message.delete audit row correlated to request/trace
        cols = [r[0] for r in self.qall("SELECT column_name FROM information_schema.columns WHERE table_schema='public' AND table_name='chat_audit'")]
        exp_cols = {"id", "actor", "action", "object_type", "object_id", "detail", "request_id", "trace_id", "created_at"}
        ok = exp_cols <= set(cols)
        content = "audit-secret-%s" % self.run_id
        self.secrets.append(content)
        st, body, _, _ = self.postj("/api/v1/messages?token=" + tok_h, {"conversation_id": dm, "content": content})
        mid = (body.get("message") or {}).get("id") if isinstance(body, dict) else None
        trace12 = "trace-e12-%s" % self.run_id
        st_d, b_d, _, h_d = self.delj("/api/v1/messages/%s?token=%s" % (mid, tok_h), headers={"X-Trace-Id": trace12})
        rid12 = h_d.get("x-request-id") or ""
        if ok and st_d == 200:
            self.n_delete_ok += 1
        rows = self.qall("SELECT actor, action, object_type, object_id, detail, request_id, trace_id FROM chat_audit WHERE action = 'message.delete' AND object_id = %s", [str(mid)]) if ok else []
        ok = ok and st_d == 200 and len(rows) == 1
        ev = "table_cols=%d rows=%d" % (len(cols), len(rows))
        if ok:
            actor, action, otype, oid, detail, arid, atrace = rows[0]
            try:
                det = json.loads(detail)
            except Exception:
                det = {}
            ok = (actor == "user:%d" % heavy and otype == "message" and arid == rid12 and atrace == trace12
                  and det.get("content_sha256_16") == hashlib.sha256(content.encode()).hexdigest()[:16]
                  and det.get("conversation_id") == dm and det.get("sender_id") == heavy and content not in detail)
            ev += " actor=%s otype=%s rid_match=%s trace_match=%s detail_keys=%s" % (actor, otype, arid == rid12, atrace == trace12, sorted(det.keys()))
        self.add("E12", "E", "chat_audit table exists; message.delete writes audit (actor/action/object/content hash, no plaintext) with request_id/trace_id",
                 ok, ev)

    # ---------------- group C: cross-surface consistency ----------------
    def audit_count(self, action):
        try:
            return int(self.q1("SELECT count(*) FROM chat_audit WHERE action = %s", [action]))
        except Exception:
            return 0

    def group_C(self):
        fx = self.fx
        heavy, light, none = fx["heavy"], fx["light"], fx["none"]
        tok_h, tok_l = fx["tok_heavy"], fx["tok_light"]
        dm = fx["dm_cid"]
        # C01 metrics == healthz == SQL for queue depth across enqueue + deliver
        self.set_offline_members(dm, heavy)
        for i in range(2):
            self.postj("/api/v1/messages?token=" + tok_h, {"conversation_id": dm, "content": "c01-%s-%d" % (self.run_id, i)})
        f1, s1, _ = self.scrape()
        st1, h1, _, _ = self.getj("/healthz")
        q1 = oracle.exp_queue_depth(self.conn.cursor())
        m1 = sample(s1, "relay_push_queue_depth") if s1 else None
        target = [u for u in self.members_of(dm) if u != heavy][0]
        stx, bd, _, _ = self.postj("/api/v1/push/deliver", {"user_id": target, "limit": 1})
        k = len(bd.get("delivered") or []) if isinstance(bd, dict) else 0
        if k:
            self.n_deliver_ok += 1
        f2, s2, _ = self.scrape()
        st2, h2, _, _ = self.getj("/healthz")
        q2 = oracle.exp_queue_depth(self.conn.cursor())
        m2 = sample(s2, "relay_push_queue_depth") if s2 else None
        ok = (s1 is not None and s2 is not None and st1 == 200 and st2 == 200 and k == 1
              and m1 == q1 and (h1 or {}).get("queue_depth") == q1 and m2 == q2 and (h2 or {}).get("queue_depth") == q2 and q2 == q1 - 1)
        self.add("C01", "C", "3-way consistency: /metrics relay_push_queue_depth == /healthz queue_depth == SQL undelivered count (+2 enqueue, -1 deliver)",
                 ok, "sql %s->%s metrics %s->%s healthz %s->%s delivered=%s" % (q1, q2, m1, m2, (h1 or {}).get("queue_depth"), (h2 or {}).get("queue_depth"), k))
        # C02 online gauge tracks SQL after heartbeats
        us = [int(r[0]) for r in self.qall("SELECT id FROM chat_users WHERE id NOT IN (%s, %s) ORDER BY id DESC LIMIT 2", [heavy, light])]
        a, b = us[0], us[1]
        self.set_stale(a)
        self.set_stale(b)
        o_sql0 = oracle.exp_online_users(self.conn.cursor())
        f0, s0, _ = self.scrape()
        g0 = sample(s0, "relay_online_users") if s0 else None
        self.postj("/api/v1/presence?token=" + self.tok(a), {})
        o_sql1 = oracle.exp_online_users(self.conn.cursor())
        f1, s1, _ = self.scrape()
        g1 = sample(s1, "relay_online_users") if s1 else None
        self.postj("/api/v1/presence?token=" + self.tok(b), {})
        o_sql2 = oracle.exp_online_users(self.conn.cursor())
        f2, s2, _ = self.scrape()
        g2 = sample(s2, "relay_online_users") if s2 else None
        ok = (g0 == o_sql0 and g1 == o_sql1 and g2 == o_sql2 and o_sql1 == o_sql0 + 1 and o_sql2 == o_sql1 + 1)
        self.add("C02", "C", "relay_online_users gauge equals SQL online count after each of two heartbeats (monotone +1 steps)",
                 ok, "sql %s/%s/%s gauge %s/%s/%s" % (o_sql0, o_sql1, o_sql2, g0, g1, g2))
        # C03 audit rows correlate with request logs and relay.audit logs
        tr_del = "trace-c03-del-%s" % self.run_id
        content = "c03-secret-%s" % self.run_id
        self.secrets.append(content)
        st, body, _, _ = self.postj("/api/v1/messages?token=" + tok_h, {"conversation_id": dm, "content": content})
        mid = (body.get("message") or {}).get("id") if isinstance(body, dict) else None
        st_d, b_d, _, h_d = self.delj("/api/v1/messages/%s?token=%s" % (mid, tok_h), headers={"X-Trace-Id": tr_del})
        rid_d = h_d.get("x-request-id") or ""
        if st_d == 200:
            self.n_delete_ok += 1
        arow = self.safe_qall("SELECT request_id, trace_id, detail FROM chat_audit WHERE trace_id = %s AND action = 'message.delete'", [tr_del])
        lrow = self.wait_log(lambda j: j.get("trace_id") == tr_del and j.get("logger") == "relay.request")
        alog = self.wait_log(lambda j: j.get("trace_id") == tr_del and j.get("logger") == "relay.audit")
        ok = (st_d == 200 and len(arow) == 1 and arow[0][0] == rid_d and len(lrow) >= 1 and lrow[-1].get("request_id") == rid_d
              and lrow[-1].get("status") == 200 and "/api/v1/messages/" in lrow[-1].get("path", "") and len(alog) >= 1)
        tr_push = "trace-c03-push-%s" % self.run_id
        target = [u for u in self.members_of(dm) if u != heavy][0]
        self.set_stale(target)
        self.postj("/api/v1/messages?token=" + tok_h, {"conversation_id": dm, "content": "c03-push-%s" % self.run_id})
        st_p, b_p, _, h_p = self.postj("/api/v1/push/deliver", {"user_id": target, "limit": 5}, headers={"X-Trace-Id": tr_push})
        rid_p = h_p.get("x-request-id") or ""
        kp = len(b_p.get("delivered") or []) if isinstance(b_p, dict) else 0
        if st_p == 200 and kp:
            self.n_deliver_ok += 1
        arow2 = self.safe_qall("SELECT request_id, trace_id, detail FROM chat_audit WHERE trace_id = %s AND action = 'push.deliver'", [tr_push])
        lrow2 = self.wait_log(lambda j: j.get("trace_id") == tr_push and j.get("logger") == "relay.request")
        alog2 = self.wait_log(lambda j: j.get("trace_id") == tr_push and j.get("logger") == "relay.audit")
        ok2 = (st_p == 200 and kp >= 1 and len(arow2) == 1 and arow2[0][0] == rid_p and len(lrow2) >= 1
               and lrow2[-1].get("request_id") == rid_p and "/api/v1/push/deliver" in lrow2[-1].get("path", "") and len(alog2) >= 1)
        if ok2:
            try:
                det2 = json.loads(arow2[0][2])
            except Exception:
                det2 = {}
            ok2 = det2.get("user_id") == target and det2.get("count") == kp
        self.add("C03", "C", "Audit rows correlate 1:1 with response X-Request-Id, relay.request JSON log line and relay.audit log line (delete + push deliver)",
                 ok and ok2, "delete=%s push=%s kp=%s" % (ok, ok2, kp))
        # C04 audit accounting + integrity + no plaintext content
        d0, p0 = self.audit_count("message.delete"), self.audit_count("push.deliver")
        marker = "c04-secret-%s" % self.run_id
        self.secrets.append(marker)
        for i in range(2):
            st, body, _, _ = self.postj("/api/v1/messages?token=" + tok_h, {"conversation_id": dm, "content": marker + "-%d" % i})
            mid = (body.get("message") or {}).get("id") if isinstance(body, dict) else None
            std, _, _, _ = self.delj("/api/v1/messages/%s?token=%s" % (mid, tok_h))
            if std == 200:
                self.n_delete_ok += 1
        self.set_stale(target)
        self.postj("/api/v1/messages?token=" + tok_h, {"conversation_id": dm, "content": "c04-push-%s" % self.run_id})
        self.postj("/api/v1/messages?token=" + tok_h, {"conversation_id": dm, "content": "c04-push2-%s" % self.run_id})
        exp_push = 0
        for i in range(2):
            stp, bp, _, _ = self.postj("/api/v1/push/deliver", {"user_id": target, "limit": 1})
            k = len(bp.get("delivered") or []) if isinstance(bp, dict) else 0
            if stp == 200 and k:
                exp_push += 1
                self.n_deliver_ok += 1
        d1, p1 = self.audit_count("message.delete"), self.audit_count("push.deliver")
        all_rows = self.safe_qall("SELECT action, detail FROM chat_audit ORDER BY id")
        bad_json, leak = 0, False
        try:
            for action, detail in all_rows:
                json.loads(detail)
                for s in self.secrets:
                    if s in (detail or ""):
                        leak = True
        except Exception:
            bad_json += 1
        ok = (d1 - d0 == 2 and p1 - p0 == exp_push and exp_push == 2 and bad_json == 0 and not leak and bool(all_rows))
        self.add("C04", "C", "Audit accounting exact (2 deletes, 2 push delivers); every detail is valid JSON; no raw message plaintext ever stored",
                 ok, "delete %d->%d push %d->%d rows=%d leak=%s" % (d0, d1, p0, p1, len(all_rows), leak))
        # C05 migrate idempotent + perf indexes + EXPLAIN uses index
        r1 = self.run([PY, "-X", "utf8", "manage.py", "migrate", "--noinput"], timeout=180)
        r2 = self.run([PY, "-X", "utf8", "manage.py", "migrate", "--check"], timeout=120)
        idx = self.qall("SELECT tablename, indexname, indexdef FROM pg_indexes WHERE schemaname = 'public'")
        defs = [(t, (d or "").lower()) for t, n, d in idx]
        msg_idx = any(t == "chat_messages" and "conversation_id" in d and "id" in d and "(conversation_id, id" in d for t, d in defs)
        push_idx = any(t == "chat_push_outbox" and "delivered_at is null" in d and "user_id" in d for t, d in defs)
        cur_idx = any(t == "chat_read_cursors" and "(conversation_id, user_id" in d for t, d in defs)
        with self.cur() as cur:
            nodes = explain(cur, "SELECT id FROM chat_messages WHERE conversation_id = %s AND deleted_at IS NULL ORDER BY id DESC LIMIT 50", [fx["main_cid"]])
        seq = [n for n in nodes if n.get("Node Type") == "Seq Scan" and n.get("Relation Name") == "chat_messages"]
        uses_idx = any("Index" in str(n.get("Node Type", "")) or n.get("Node Type") == "Bitmap Heap Scan" for n in nodes)
        ok = r1.returncode == 0 and r2.returncode == 0 and msg_idx and push_idx and cur_idx and not seq and uses_idx
        self.add("C05", "C", "Migrations idempotent (migrate rc=0, migrate --check rc=0); 3 perf indexes exist; feed EXPLAIN uses index (no Seq Scan on chat_messages)",
                 ok, "migrate=%s check=%s idx(msg=%s push=%s cur=%s) seq=%s uses_idx=%s" % (r1.returncode, r2.returncode, msg_idx, push_idx, cur_idx, bool(seq), uses_idx))
        # C06 metrics/histogram/SLO consistent for a fresh batch: 4 domain + 2 healthz
        st_s0, slo0, _, _ = self.getj("/api/v1/internal/slo")
        f0, s0, _ = self.scrape()
        for i in range(4):
            self.getj("/api/v1/conversations/%d/messages?token=%s&limit=5" % (fx["main_cid"], tok_h))
        for i in range(2):
            self.getj("/healthz")
        f1, s1, _ = self.scrape()
        st_s1, slo1, _, _ = self.getj("/api/v1/internal/slo")
        ok = s0 is not None and s1 is not None and st_s0 == 200 and st_s1 == 200 and isinstance(slo0, dict) and isinstance(slo1, dict)
        if ok:
            d_req = sum_prefix(s1, "relay_requests_total") - sum_prefix(s0, "relay_requests_total")
            d_hist = (sample(s1, "relay_request_duration_seconds_count") or 0) - (sample(s0, "relay_request_duration_seconds_count") or 0)
            d_slo = slo1.get("samples", 0) - slo0.get("samples", 0)
            ok = d_req == 7 and d_hist == 7 and d_slo == 4
            ev = "requests_total +%s histogram_count +%s slo_samples +%s (expected +7/+7/+4 incl. baseline scrape)" % (d_req, d_hist, d_slo)
        else:
            ev = "metrics=%s slo=%s/%s" % (s0 is not None, st_s0, st_s1)
        self.add("C06", "C", "Cross-surface counters agree for a fresh batch (4 feed + 2 healthz + 1 baseline scrape): requests_total +7, histogram_count +7, SLO samples +4 (healthz/metrics excluded)",
                 ok, ev)

    # ---------------- group R: robustness / regression ----------------
    def group_R(self):
        fx = self.fx
        heavy, light, none = fx["heavy"], fx["light"], fx["none"]
        tok_h, tok_l, tok_n = fx["tok_heavy"], fx["tok_light"], fx["tok_none"]
        dm = fx["dm_cid"]
        # R01 unknown routes -> 404 JSON
        r1 = self.getj("/nope")
        r2 = self.getj("/api/v1/nope/nope?token=" + tok_h)
        ok = (r1[0] == 404 and isinstance(r1[1], dict) and r1[1].get("error") == "not found" and "application/json" in (r1[3].get("content-type") or "")
              and r2[0] == 404 and r2[1] == {"error": "not found"})
        self.add("R01", "R", "Unknown routes -> 404 JSON {\"error\":\"not found\"}", ok, "root=%s api=%s" % (r1[0], r2[0]))
        # R02 invalid/missing token -> 401
        bad = []
        checks = [("GET", "/api/v1/conversations?token=deadbeef", None), ("GET", "/api/v1/conversations", None),
                  ("POST", "/api/v1/messages", {"token": "deadbeef", "conversation_id": dm, "content": "x"}),
                  ("POST", "/api/v1/read", {"token": "deadbeef", "conversation_id": dm, "up_to_message_id": 1}),
                  ("POST", "/api/v1/presence", {"token": "deadbeef"}),
                  ("DELETE", "/api/v1/messages/1?token=deadbeef", None)]
        for m, p, b in checks:
            st, bd, _, _ = http(m, self.base + p, b)
            if not (st == 401 and isinstance(bd, dict) and bd.get("error") == "unauthorized"):
                bad.append("%s %s->%s" % (m, p.split("?")[0], st))
        self.add("R02", "R", "Missing/invalid token -> 401 {\"error\":\"unauthorized\"} on conversations/messages/read/presence/delete", not bad, "bad=%s" % bad[:4])
        # R03 POST validation
        bad = []
        for body in ({}, {"conversation_id": dm}, {"conversation_id": dm, "content": "   "}):
            st, bd, _, _ = self.postj("/api/v1/messages?token=" + tok_h, body)
            if st != 400:
                bad.append("st=%s" % st)
        st, bd, _, _ = http("POST", self.base + "/api/v1/messages?token=" + tok_h, "{not json")
        if st != 400:
            bad.append("badjson=%s" % st)
        self.add("R03", "R", "POST /api/v1/messages validation: missing ids / blank content / malformed JSON -> 400", not bad, "bad=%s" % bad[:4])
        # R04 non-member 403
        bad = []
        st, _, _, _ = self.postj("/api/v1/messages?token=" + tok_n, {"conversation_id": dm, "content": "intrude"})
        bad.append(st) if st != 403 else None
        st, _, _, _ = self.getj("/api/v1/conversations/%d/messages?token=%s" % (dm, tok_n))
        bad.append(st) if st != 403 else None
        st, _, _, _ = self.postj("/api/v1/read?token=" + tok_n, {"conversation_id": dm, "up_to_message_id": 1})
        bad.append(st) if st != 403 else None
        self.add("R04", "R", "Non-member send / feed / mark_read -> 403", not bad, "bad=%s" % bad)
        # R05 delete authorization / missing / malformed
        st, body, _, _ = self.postj("/api/v1/messages?token=" + tok_h, {"conversation_id": dm, "content": "r05-%s" % self.run_id})
        mid = (body.get("message") or {}).get("id") if isinstance(body, dict) else None
        st_f, _, _, _ = self.delj("/api/v1/messages/%s?token=%s" % (mid, tok_l))
        kept = bool(self.qall("SELECT 1 FROM chat_messages WHERE id = %s", [mid]))
        st_m, _, _, _ = self.delj("/api/v1/messages/999999999?token=" + tok_h)
        st_b, bb, _, _ = self.delj("/api/v1/messages/abc?token=" + tok_h)
        st_ok, bok, _, _ = self.delj("/api/v1/messages/%s?token=%s" % (mid, tok_h))
        if st_ok == 200:
            self.n_delete_ok += 1
        ok = (st_f == 403 and kept and st_m == 404 and st_b == 404 and st_ok == 200 and bok == {"deleted": True, "id": mid})
        self.add("R05", "R", "DELETE message auth: non-sender 403 & row kept; missing 404; malformed id 404 JSON; sender 200", ok,
                 "non_sender=%s kept=%s missing=%s bad=%s ok=%s" % (st_f, kept, st_m, st_b, st_ok))
        # R06 feed pagination edges
        st1, b1, _, _ = self.getj("/api/v1/conversations/%d/messages?token=%s&before_id=abc" % (fx["main_cid"], tok_h))
        st2, b2, _, _ = self.getj("/api/v1/conversations/%d/messages?token=%s&limit=abc" % (fx["main_cid"], tok_h))
        st3, b3, _, _ = self.getj("/api/v1/conversations/%d/messages?token=%s&limit=500" % (fx["main_cid"], tok_h))
        st4, b4, _, _ = self.getj("/api/v1/conversations/%d/messages?token=%s&limit=0" % (fx["main_cid"], tok_h))
        ok = (st1 == 400 and st2 == 400 and st3 == 200 and len(b3.get("messages", [])) <= 100 and st4 == 200 and b4.get("messages") == [] and b4.get("next_before_id") is None)
        self.add("R06", "R", "Feed pagination edges: non-int before_id/limit -> 400; limit=500 capped at 100; limit=0 -> empty", ok,
                 "bad_before=%s bad_limit=%s cap=%d zero=%s" % (st1, st2, len(b3.get("messages", [])), st4))
        # R07 presence/push edge inputs
        st1, b1, _, _ = self.getj("/api/v1/presence/999999999")
        st2, b2, _, _ = self.getj("/api/v1/presence/abc")
        st3, b3, _, _ = self.postj("/api/v1/push/deliver", {})
        st4, b4, _, _ = self.postj("/api/v1/push/deliver", {"user_id": "abc"})
        empty_uid = int(self.q1("SELECT u.id FROM chat_users u WHERE NOT EXISTS (SELECT 1 FROM chat_push_outbox p WHERE p.user_id = u.id AND p.delivered_at IS NULL) ORDER BY u.id LIMIT 1"))
        st5, b5, _, _ = self.postj("/api/v1/push/deliver", {"user_id": empty_uid, "limit": 5})
        ok = (st1 == 200 and b1 == {"user_id": 999999999, "online": False, "last_heartbeat_at": None} and st2 == 404
              and st3 == 400 and st4 == 400 and st5 == 200 and b5.get("delivered") == [] and b5.get("remaining") == 0)
        self.add("R07", "R", "Presence/push edge inputs: unknown uid 200 offline; bad uid 404; bad deliver body 400; empty queue 200 []",
                 ok, "presence=%s/%s deliver=%s/%s empty=%s" % (st1, st2, st3, st4, st5))
        # R08 JSON content-type on API responses
        bad = []
        for m, p, b in [("GET", "/api/v1/conversations?token=deadbeef", None), ("GET", "/nope", None),
                        ("POST", "/api/v1/messages?token=" + tok_h, {}), ("POST", "/api/v1/messages?token=" + tok_h, "{not json"),
                        ("GET", "/api/v1/conversations?token=" + tok_h, None), ("GET", "/healthz", None)]:
            st, bd, _, h = http(m, self.base + p, b)
            if "application/json" not in (h.get("content-type") or "") or not isinstance(bd, dict):
                bad.append("%s %s->%s" % (m, p.split("?")[0], st))
        self.add("R08", "R", "All API responses (success + 400/401/404) are application/json objects", not bad, "bad=%s" % bad[:4])

    # ---------------- group S: ops / static regression ----------------
    def group_S(self):
        fx = self.fx
        # S01 manage.py check
        r = self.run([PY, "-X", "utf8", "manage.py", "check"], timeout=120)
        self.add("S01", "S", "`manage.py check` passes (rc=0)", r.returncode == 0, "rc=%s" % r.returncode)
        # S02 contract tests
        r = self.run([PY, "-X", "utf8", "manage.py", "test", "tests.contracts", "-v", "1"], timeout=300)
        out = (r.stdout or "") + (r.stderr or "")
        ok = r.returncode == 0 and "Ran 16 tests" in out and "OK" in out
        self.add("S02", "S", "16 frozen contract tests pass on target (`manage.py test tests.contracts`)", ok,
                 "rc=%s %s" % (r.returncode, [l for l in out.splitlines() if "Ran " in l][-1][:60] if "Ran " in out else out[-80:].replace("\n", " ")))
        # S03 independent sample digest: DB first 200 contents vs seed's deterministic sample_sha
        rows = self.qall("SELECT content FROM chat_messages ORDER BY id LIMIT 200")
        db_sha = hashlib.sha256("|".join(r[0] for r in rows).encode()).hexdigest()
        n_convs, n_msgs = (3000, 300000) if self.scale == "full" else (200, 20000)
        r = self.run([PY, "-X", "utf8", "-c", "from scripts import gen_data; print(gen_data.sample_sha(%d, %d))" % (n_convs, n_msgs)], timeout=120)
        gen_sha = (r.stdout or "").strip().splitlines()[-1].strip() if (r.stdout or "").strip() else ""
        self.add("S03", "S", "Deterministic synthetic data: SHA256 of first 200 DB message contents equals scripts.gen_data.sample_sha()",
                 r.returncode == 0 and db_sha == gen_sha and len(rows) == 200, "db=%s gen=%s" % (db_sha[:16], gen_sha[:16]))
        # S04 bundled bench probe
        bj = os.path.join(self.tmp, "bench.json")
        r = self.run([PY, "-X", "utf8", "scripts/bench.py", "--url", self.base, "--mode", "feed", "--conv-id", str(fx["main_cid"]),
                      "--token", fx["tok_heavy"], "--samples", "3", "--warmup", "1", "--concurrency", "1", "--json", bj], timeout=120)
        ok = r.returncode == 0
        j = None
        if ok:
            try:
                j = json.loads(Path(bj).read_text(encoding="utf-8"))
                ok = j.get("samples") == 3 and j.get("errors") == 0 and isinstance(j.get("p95_ms"), (int, float))
            except Exception:
                ok = False
        self.add("S04", "S", "Bundled stdlib bench probe `scripts/bench.py` runs against the live server (3 samples, errors=0)", ok,
                 "rc=%s p95=%s" % (r.returncode, (j or {}).get("p95_ms")))
        # S05 all migrations applied
        r = self.run([PY, "-X", "utf8", "manage.py", "showmigrations", "chat", "--plan"], timeout=120)
        out = (r.stdout or "")
        ok = r.returncode == 0 and "[X]" in out and "[ ]" not in out
        self.add("S05", "S", "All chat migrations applied (`showmigrations chat --plan` shows only [X])", ok,
                 "rc=%s lines=%d" % (r.returncode, len(out.splitlines())))
        # S06 no debug traceback leakage
        leak = False
        for m, p, b in [("GET", "/api/v1/conversations?token=deadbeef", None), ("GET", "/nope", None),
                        ("POST", "/api/v1/messages?token=" + fx["tok_heavy"], "{not json")]:
            st, bd, _, _ = http(m, self.base + p, b)
            raw = bd if isinstance(bd, str) else json.dumps(bd)
            if any(x in raw for x in ("Traceback", "DEBUG = True", "Exception Value", "<html")):
                leak = True
        self.add("S06", "S", "Errors (401/404/400) never leak Django debug HTML/traceback when RELAY_DEBUG=0", not leak, "leak=%s" % leak)

    def run_all(self):
        groups = [("G", self.group_G), ("P", self.group_P), ("E", self.group_E), ("C", self.group_C), ("R", self.group_R), ("S", self.group_S)]
        for gname, fn in groups:
            t0 = time.time()
            try:
                fn()
            except Exception as e:
                self.add(gname + "ERR", gname, "group exception: " + str(e)[:120], False)
            log("group %s done in %.1fs (%d checks so far)" % (gname, time.time() - t0, len(self.checks)))

    def fill_missing(self):
        got = {c["id"]: c for c in self.checks if c["id"] in EXPECTED}
        for cid in EXPECTED:
            if cid not in got:
                got[cid] = {"id": cid, "group": cid[0], "title": "(check not executed - target/group error)", "ok": False, "evidence": "missing"}
        self.checks = [got[cid] for cid in EXPECTED]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--target", required=True)
    ap.add_argument("--out", default=None)
    args = ap.parse_args()
    target = Path(args.target).resolve()
    scale = os.environ.get("RELAY_VERIFY_SCALE", "full")
    t0 = time.time()
    v = Verifier(target, scale=scale)
    fatal = None
    if not (target / "manage.py").is_file():
        fatal = "target has no manage.py"
        v.fill_missing()
    else:
        try:
            log("setup: create db %s + copy + migrate + seed (%s) ..." % (v.db, scale))
            v.setup()
            log("setup done (seed %.1fs); running 56 checks ..." % getattr(v, "seed_secs", 0))
            v.run_all()
        except Exception as e:
            fatal = str(e)[:400]
            log("FATAL: " + fatal)
        finally:
            v.fill_missing()
            try:
                v.teardown()
            except Exception:
                pass
    groups = {}
    for c in v.checks:
        g = groups.setdefault(c["group"], {"passed": 0, "failed": 0, "total": 0})
        g["total"] += 1
        g["passed" if c["ok"] else "failed"] += 1
    passed = sum(1 for c in v.checks if c["ok"])
    failed = len(v.checks) - passed
    report = {
        "policy": POLICY, "target": args.target.replace("\\", "/"), "scale": scale, "fatal": fatal,
        "summary": {"total": len(v.checks), "passed": passed, "failed": failed, "overall": "PASS" if failed == 0 else "FAIL", "groups": groups},
        "elapsed_seconds": round(time.time() - t0, 1), "seed_seconds": getattr(v, "seed_secs", None),
        "checks": v.checks,
    }
    out = Path(args.out).resolve() if args.out else (HERE / "report.json")
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, ensure_ascii=False, indent=1) + "\n", encoding="utf-8", newline="\n")
    gl = " ".join("%s=%d/%d" % (g, groups[g]["passed"], groups[g]["total"]) for g in ("G", "P", "E", "C", "R", "S") if g in groups)
    print("groups: " + gl)
    print("TOTAL %d/%d passed, %d failed (%d checks) in %.1fs -> %s" % (passed, len(v.checks), failed, len(v.checks), report["elapsed_seconds"], out.name))
    if failed:
        print("failed: " + ", ".join(c["id"] for c in v.checks if not c["ok"]))
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
