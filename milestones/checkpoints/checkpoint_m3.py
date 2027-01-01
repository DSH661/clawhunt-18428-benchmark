# -*- coding: utf-8 -*-
"""M3 checkpoint: dependency-aware healthz, audit table/writes, perf indexes and N+1 removal in reference."""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import _lib


def main():
    ref = "solution/reference/"
    v = _lib.read(ref + "chat/views.py")
    au = _lib.read(ref + "chat/audit.py")
    m2 = _lib.read(ref + "chat/migrations/0002_audit.py")
    m3 = _lib.read(ref + "chat/migrations/0003_perf_indexes.py")
    health_ok = ("SELECT 1" in v and "chat_push_outbox WHERE delivered_at IS NULL" in v and "RELAY_HEALTH_QUEUE_MAX" in v
                 and '"status": "ok" if ok else "degraded"' in v and "status=200 if ok else 503" in v)
    audit_ok = ('name="AuditEvent"' in m2 and '"chat_audit"' in m2 and all(c in m2 for c in ("actor", "action", "object_type", "object_id", "detail", "request_id", "trace_id"))
                and "def write_audit" in au and "message.delete" in v and "push.deliver" in v and "content_fingerprint" in au)
    perf_ok = (m3.count("CREATE INDEX") >= 3 and "ix_chat_messages_conv_id" in m3 and "ix_chat_push_undelivered" in m3
               and "WHERE delivered_at IS NULL" in m3 and "ix_chat_readcursor_conv_user" in m3)
    nplus_ok = ('select_related("sender")' in v and "Coalesce(Subquery(cursor" in v and 'Count("conversation__members"' in v
                and "User.objects.get(pk=m.sender_id)" not in v and "for m in Member.objects.filter(user_id=u.id)" not in v
                and "Presence.objects.filter(user_id__in=" in v)
    env = _lib.env_with_db()
    chk = _lib.run([_lib.PY, "-X", "utf8", "manage.py", "check"], cwd=_lib.PKG / "solution" / "reference", env=env, timeout=120)
    ok = health_ok and audit_ok and perf_ok and nplus_ok and chk.returncode == 0
    _lib.finish("M3", "health/audit/perf", ok,
                {"health": health_ok, "audit": audit_ok, "perf_indexes": perf_ok, "n_plus_one_fix": nplus_ok, "manage_check_rc": chk.returncode})


if __name__ == "__main__":
    main()
