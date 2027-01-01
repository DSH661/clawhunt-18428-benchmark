#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Relay 确定性种子脚本（PostgreSQL COPY，幂等）。

Usage:
    RELAY_DB_NAME=relay_dev python scripts/seed.py            # 全量（5000 用户 / 3000 会话 / 30 万消息）
    python scripts/seed.py --scale small                      # 小规模（300 / 200 / 2 万消息；快速验证用）
    python scripts/seed.py --no-truncate                      # 不清空（追加）
"""
import argparse
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "relay_site.settings")
import django  # noqa: E402
django.setup()
import psycopg  # noqa: E402
from django.conf import settings  # noqa: E402

from scripts import gen_data  # noqa: E402


def dsn():
    db = settings.DATABASES["default"]
    return "postgresql://%s:%s@%s:%s/%s" % (db["USER"], db["PASSWORD"], db["HOST"], db["PORT"], db["NAME"])


def seed(users, convs, msgs, truncate=True):
    t0 = time.time()
    conn = psycopg.connect(dsn())
    conn.autocommit = False
    with conn.cursor() as _c:
        _c.execute("SET LOCAL synchronous_commit = off")
    windows = gen_data.id_windows(convs, msgs)
    with conn.cursor() as cur:
        if truncate:
            cur.execute("TRUNCATE chat_push_outbox, chat_messages, chat_read_cursors, chat_members, chat_presence, chat_conversations, chat_users RESTART IDENTITY")
        with cur.copy("COPY chat_users (id, name, handle, api_token, created_at) FROM STDIN") as cp:
            for row in gen_data.gen_users(users):
                cp.write_row(row)
        with cur.copy("COPY chat_conversations (id, kind, title, owner_user_id, created_at) FROM STDIN") as cp:
            for row in gen_data.gen_conversations(convs):
                cp.write_row(row)
        n_members = 0
        with cur.copy("COPY chat_members (id, conversation_id, user_id, joined_at) FROM STDIN") as cp:
            for row in gen_data.gen_members(convs, users):
                cp.write_row(row)
                n_members += 1
        n_msgs = 0
        with cur.copy("COPY chat_messages (id, conversation_id, sender_id, content, created_at) FROM STDIN") as cp:
            mid = 1
            for (cid, sender, content, t) in gen_data.gen_messages(msgs, convs, users):
                cp.write_row((mid, cid, sender, content, t))
                mid += 1
                n_msgs += 1
        with cur.copy("COPY chat_read_cursors (id, conversation_id, user_id, last_read_message_id, updated_at) FROM STDIN") as cp:
            for (rid, cid, uid, read_id, uat) in gen_data.gen_read_cursors(users, convs, msgs):
                lo, hi = windows.get(cid, (0, 0))
                read_id = min(max(read_id, lo), hi) if hi else 0
                cp.write_row((rid, cid, uid, read_id, uat))
        with cur.copy("COPY chat_presence (user_id, last_heartbeat_at) FROM STDIN") as cp:
            for row in gen_data.gen_presence(users):
                cp.write_row(row)
        push_count = 120 if (users, convs, msgs) == (gen_data.USERS, gen_data.CONVERSATIONS, gen_data.MESSAGES) else 30
        with cur.copy("COPY chat_push_outbox (id, user_id, message_id, trace_context, created_at) FROM STDIN") as cp:
            for row in gen_data.gen_push_outbox(users, msgs, count=push_count):
                cp.write_row(row)
        for table in ("chat_users", "chat_conversations", "chat_members", "chat_messages",
                      "chat_read_cursors", "chat_push_outbox"):
            # 表名全部来自本脚本内固定常量，非外部输入
            cur.execute("SELECT setval(pg_get_serial_sequence('%s', 'id'), (SELECT COALESCE(MAX(id), 0) FROM %s))" % (table, table))
        cur.execute("ANALYZE chat_users")
        cur.execute("ANALYZE chat_conversations")
        cur.execute("ANALYZE chat_members")
        cur.execute("ANALYZE chat_messages")
        cur.execute("ANALYZE chat_read_cursors")
        cur.execute("ANALYZE chat_presence")
        cur.execute("ANALYZE chat_push_outbox")
    conn.commit()
    conn.close()
    return round(time.time() - t0, 1), n_members, n_msgs


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--scale", choices=["small", "full"], default="full")
    ap.add_argument("--no-truncate", action="store_true")
    args = ap.parse_args()
    if args.scale == "small":
        pack = gen_data.SMALL
    else:
        pack = (gen_data.USERS, gen_data.CONVERSATIONS, gen_data.MESSAGES)
    secs, n_members, n_msgs = seed(*pack, truncate=not args.no_truncate)
    print("seed: OK scale=%s users=%d conversations=%d members=%d messages=%d secs=%.1f sample_sha=%s" % (
        args.scale, pack[0], pack[1], n_members, n_msgs, secs, gen_data.sample_sha(pack[1], pack[2])[:12]))


if __name__ == "__main__":
    main()
