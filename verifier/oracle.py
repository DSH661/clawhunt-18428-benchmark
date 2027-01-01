# -*- coding: utf-8 -*-
"""Independent Oracle for the Relay IM service (#18428).

Uses only plain SQL over the verifier's own psycopg connection and the documented HTTP
contract; never imports target code. Every expected list/count/timestamp is recomputed
from the database with independent queries.
"""
from __future__ import annotations

import datetime

BUDGETS = {
    "convlist_heavy_ms": 450.0,
    "convlist_heavy_xact": 20,
    "convlist_light_ms": 150.0,
    "convlist_light_xact": 8,
    "feed50_xact": 12,
    "feed100_xact": 12,
    "feed100_ms": 200.0,
    "feed50_ms": 180.0,
    "send_xact": 16,
    "send_ms": 150.0,
    "markread_xact": 8,
    "presence_xact": 8,
    "concurrent_p95_ms": 700.0,
    "healthz_ms": 150.0,
}


def iso(dt):
    """Format a DB timestamp exactly like the service does (UTC naive ISO-8601 + Z)."""
    if dt is None:
        return None
    if hasattr(dt, "astimezone"):
        if getattr(dt, "tzinfo", None) is not None:
            dt = dt.astimezone(datetime.timezone.utc).replace(tzinfo=None)
        return dt.isoformat() + "Z"
    return str(dt) + "Z"


def exp_counts(cur):
    cur.execute(
        "SELECT (SELECT count(*) FROM chat_users), (SELECT count(*) FROM chat_conversations), "
        "(SELECT count(*) FROM chat_members), (SELECT count(*) FROM chat_messages), "
        "(SELECT count(*) FROM chat_read_cursors), (SELECT count(*) FROM chat_presence), "
        "(SELECT count(*) FROM chat_push_outbox)"
    )
    return tuple(int(x) for x in cur.fetchone())


def exp_queue_depth(cur):
    cur.execute("SELECT count(*) FROM chat_push_outbox WHERE delivered_at IS NULL")
    return int(cur.fetchone()[0])


def exp_online_users(cur):
    cur.execute("SELECT count(*) FROM chat_presence WHERE last_heartbeat_at > now() - interval '60 seconds'")
    return int(cur.fetchone()[0])


def exp_conversations(cur, uid):
    """Expected GET /api/v1/conversations?token=<uid token> body, computed with set-based SQL."""
    cur.execute(
        "SELECT c.id, c.kind, c.title FROM chat_conversations c "
        "JOIN chat_members mm ON mm.conversation_id = c.id WHERE mm.user_id = %s ORDER BY c.id",
        [uid],
    )
    convs = cur.fetchall()
    if not convs:
        return {"conversations": []}
    ids = [r[0] for r in convs]
    cur.execute(
        "SELECT DISTINCT ON (conversation_id) conversation_id, id, content, sender_id, created_at "
        "FROM chat_messages WHERE deleted_at IS NULL AND conversation_id = ANY(%s) "
        "ORDER BY conversation_id, id DESC",
        [ids],
    )
    last = {r[0]: r for r in cur.fetchall()}
    cur.execute(
        "SELECT m.conversation_id, count(*) FROM chat_messages m "
        "LEFT JOIN chat_read_cursors rc ON rc.conversation_id = m.conversation_id AND rc.user_id = %s "
        "WHERE m.deleted_at IS NULL AND m.conversation_id = ANY(%s) "
        "AND m.id > COALESCE(rc.last_read_message_id, 0) GROUP BY m.conversation_id",
        [uid, ids],
    )
    unread = {r[0]: int(r[1]) for r in cur.fetchall()}
    cur.execute(
        "SELECT conversation_id, count(*) FROM chat_members WHERE conversation_id = ANY(%s) GROUP BY conversation_id",
        [ids],
    )
    mem = {r[0]: int(r[1]) for r in cur.fetchall()}
    out = []
    for cid, kind, title in convs:
        l = last.get(cid)
        out.append({
            "id": int(cid), "kind": kind, "title": title,
            "last_message": ({"id": int(l[1]), "content": l[2], "sender_id": int(l[3]), "created_at": iso(l[4])} if l else None),
            "unread_count": int(unread.get(cid, 0)),
            "members_count": int(mem.get(cid, 0)),
        })
    return {"conversations": out}


def exp_feed(cur, cid, before_id=None, limit=50):
    limit = min(int(limit), 100)
    where, args = ["m.conversation_id = %s", "m.deleted_at IS NULL"], [int(cid)]
    if before_id:
        where.append("m.id < %s")
        args.append(int(before_id))
    cur.execute(
        "SELECT m.id, m.conversation_id, m.sender_id, u.name, m.content, m.created_at "
        "FROM chat_messages m JOIN chat_users u ON u.id = m.sender_id WHERE " + " AND ".join(where) +
        " ORDER BY m.id DESC LIMIT %s",
        args + [limit],
    )
    rows = cur.fetchall()
    msgs = [{"id": int(r[0]), "conversation_id": int(r[1]), "sender_id": int(r[2]), "sender_name": r[3],
             "content": r[4], "created_at": iso(r[5])} for r in rows]
    next_before = msgs[-1]["id"] if len(msgs) == limit and msgs else None
    return {"messages": msgs, "next_before_id": next_before}


def pick_fixtures(cur):
    fx = {}
    cur.execute("SELECT user_id, count(*) c FROM chat_members GROUP BY user_id ORDER BY c DESC, user_id LIMIT 1")
    fx["heavy"] = int(cur.fetchone()[0])
    cur.execute("SELECT user_id FROM chat_members GROUP BY user_id HAVING count(*) BETWEEN 1 AND 4 ORDER BY count(*), user_id LIMIT 1")
    fx["light"] = int(cur.fetchone()[0])
    cur.execute("SELECT id FROM chat_users u WHERE NOT EXISTS (SELECT 1 FROM chat_members m WHERE m.user_id = u.id) ORDER BY id LIMIT 1")
    fx["none"] = int(cur.fetchone()[0])
    cur.execute(
        "SELECT m.conversation_id, count(*) c FROM chat_messages m "
        "JOIN chat_members mm ON mm.conversation_id = m.conversation_id AND mm.user_id = %s "
        "WHERE m.deleted_at IS NULL GROUP BY m.conversation_id ORDER BY c DESC, m.conversation_id LIMIT 1",
        [fx["heavy"]],
    )
    fx["main_cid"] = int(cur.fetchone()[0])
    cur.execute(
        "SELECT conversation_id FROM chat_members WHERE conversation_id IN "
        "(SELECT conversation_id FROM chat_members WHERE user_id = %s) "
        "GROUP BY conversation_id HAVING count(*) = 2 ORDER BY conversation_id LIMIT 1",
        [fx["heavy"]],
    )
    row = cur.fetchone()
    fx["dm_cid"] = int(row[0]) if row else fx["main_cid"]
    cur.execute(
        "SELECT mm.conversation_id, count(*) c FROM chat_members mm "
        "WHERE mm.conversation_id IN (SELECT conversation_id FROM chat_members WHERE user_id = %s) "
        "GROUP BY mm.conversation_id HAVING count(*) > 2 ORDER BY c DESC, mm.conversation_id LIMIT 1",
        [fx["heavy"]],
    )
    row = cur.fetchone()
    fx["group_cid"] = int(row[0]) if row else fx["dm_cid"]
    cur.execute("SELECT conversation_id FROM chat_members WHERE user_id = %s ORDER BY conversation_id LIMIT 1", [fx["light"]])
    fx["light_cid"] = int(cur.fetchone()[0])
    cur.execute("SELECT id, api_token FROM chat_users WHERE id IN (%s, %s, %s)", [fx["heavy"], fx["light"], fx["none"]])
    tok = {}
    for uid, t in cur.fetchall():
        tok[int(uid)] = t
    fx["tok_heavy"], fx["tok_light"], fx["tok_none"] = tok[fx["heavy"]], tok[fx["light"]], tok[fx["none"]]
    return fx
