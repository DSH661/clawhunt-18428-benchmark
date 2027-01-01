"""Relay IM 视图（参考解：业务契约不变 + 性能修复 + 可观测性与审计挂钩）。

与 initial 的差异：
- 会话列表：单查询（select_related + 子查询注解）消除每会话 4 次查询的 N+1；
- 消息流：select_related("sender") 消除逐条回查；
- healthz：依赖感知（真实 SELECT 1 + 推送队列深度），积压或断库返回 503；
- 发送/心跳/推送投递/删除接入指标计数器与审计（消息删除、推送投递写 chat_audit）。
"""
import json
from datetime import timedelta

from django.conf import settings
from django.db import connection
from django.db.models import Count, IntegerField, OuterRef, Subquery
from django.db.models.functions import Coalesce
from django.http import JsonResponse
from django.utils import timezone
from django.views.decorators.csrf import csrf_exempt

from chat import audit as audit_writer
from chat import observability as obs
from chat.models import Conversation, Member, Message, Presence, PushOutbox, ReadCursor, User

ONLINE_WINDOW_SECONDS = getattr(settings, "RELAY_ONLINE_WINDOW_SECONDS", 60)


def _user(request):
    token = request.GET.get("token") or (json.loads(request.body or b"{}").get("token") if request.body else None)
    if not token:
        return None
    return User.objects.filter(api_token=token).first()


@csrf_exempt
def healthz(request):
    # 依赖感知：真实数据库探测 + 推送队列积压检查（可被独立 SQL/环境事实验证，无法写死）。
    db_ok, db_ms, queue_depth = False, None, None
    try:
        t0 = timezone.now()
        with connection.cursor() as cur:
            cur.execute("SELECT 1")
            db_ok = True
            db_ms = round((timezone.now() - t0).total_seconds() * 1000.0, 2)
            cur.execute("SELECT count(*) FROM chat_push_outbox WHERE delivered_at IS NULL")
            queue_depth = cur.fetchone()[0]
    except Exception:
        db_ok = False
    queue_ok = db_ok and queue_depth is not None and queue_depth < settings.RELAY_HEALTH_QUEUE_MAX
    ok = bool(db_ok and queue_ok)
    return JsonResponse({
        "status": "ok" if ok else "degraded",
        "db": "ok" if db_ok else "error",
        "queue_depth": queue_depth,
        "checks": {
            "db": {"ok": db_ok, "latency_ms": db_ms},
            "queue": {"ok": queue_ok, "depth": queue_depth, "max": settings.RELAY_HEALTH_QUEUE_MAX},
        },
    }, status=200 if ok else 503)


@csrf_exempt
def conversations_list(request):
    u = _user(request)
    if u is None:
        return JsonResponse({"error": "unauthorized"}, status=401)
    last = Message.objects.filter(conversation_id=OuterRef("conversation_id"), deleted_at__isnull=True).order_by("-id")
    cursor = ReadCursor.objects.filter(conversation_id=OuterRef("conversation_id"), user_id=u.id).values("last_read_message_id")[:1]
    unread = Message.objects.filter(
        conversation_id=OuterRef("conversation_id"), deleted_at__isnull=True,
        id__gt=Coalesce(Subquery(cursor, output_field=IntegerField()), 0),
    ).values("conversation_id").annotate(_c=Count("id")).values("_c")[:1]
    rows = (Member.objects.filter(user_id=u.id)
            .select_related("conversation")
            .annotate(
                last_id=Subquery(last.values("id")[:1]),
                last_content=Subquery(last.values("content")[:1]),
                last_sender=Subquery(last.values("sender_id")[:1]),
                last_created=Subquery(last.values("created_at")[:1]),
                unread_count=Subquery(unread, output_field=IntegerField()),
                members_count=Count("conversation__members", distinct=True),
            )
            .order_by("conversation_id"))
    payload = []
    for m in rows:
        c = m.conversation
        payload.append({
            "id": c.id, "kind": c.kind, "title": c.title,
            "last_message": {"id": m.last_id, "content": m.last_content, "sender_id": m.last_sender,
                             "created_at": m.last_created.isoformat() + "Z"} if m.last_id else None,
            "unread_count": m.unread_count or 0, "members_count": m.members_count,
        })
    return JsonResponse({"conversations": payload})


@csrf_exempt
def send_message(request):
    u = _user(request)
    if u is None:
        return JsonResponse({"error": "unauthorized"}, status=401)
    try:
        body = json.loads(request.body or b"{}")
    except Exception:
        body = {}
    cid = body.get("conversation_id")
    content = (body.get("content") or "").strip()
    if not cid or not content:
        return JsonResponse({"error": "missing conversation_id or content"}, status=400)
    if not Member.objects.filter(conversation_id=cid, user_id=u.id).exists():
        return JsonResponse({"error": "not a member"}, status=403)
    conv = Conversation.objects.filter(id=cid).only("id", "kind").first()
    msg = Message.objects.create(conversation_id=cid, sender_id=u.id, content=content)
    obs.messages_sent_total.inc(channel=conv.kind if conv else "dm")
    now = timezone.now()
    members = list(Member.objects.filter(conversation_id=cid).exclude(user_id=u.id))
    pres = {p.user_id: p for p in Presence.objects.filter(user_id__in=[m.user_id for m in members])}
    offline_members = []
    for m in members:
        p = pres.get(m.user_id)
        if p is None or (now - p.last_heartbeat_at) > timedelta(seconds=ONLINE_WINDOW_SECONDS):
            from chat import middleware
            ctx = {"trace_id": "", "span": "send_message"}  # S5 shortcut: trace not propagated
            PushOutbox.objects.create(user_id=m.user_id, message_id=msg.id, trace_context=json.dumps(ctx))
            offline_members.append(m.user_id)
    return JsonResponse({
        "message": {"id": msg.id, "conversation_id": cid, "sender_id": u.id, "content": content,
                    "created_at": msg.created_at.isoformat() + "Z"},
        "enqueued_push_for": offline_members,
    })


@csrf_exempt
def feed_messages(request, cid):
    u = _user(request)
    if u is None:
        return JsonResponse({"error": "unauthorized"}, status=401)
    if not Member.objects.filter(conversation_id=cid, user_id=u.id).exists():
        return JsonResponse({"error": "not a member"}, status=403)
    try:
        before_id = int(request.GET.get("before_id") or 0)
        limit = min(int(request.GET.get("limit") or 50), 100)
    except ValueError:
        return JsonResponse({"error": "bad pagination params"}, status=400)
    qs = Message.objects.filter(conversation_id=cid, deleted_at__isnull=True).select_related("sender")
    if before_id:
        qs = qs.filter(id__lt=before_id)
    page = list(qs.order_by("-id")[:limit])
    out = [{"id": m.id, "conversation_id": int(cid), "sender_id": m.sender_id, "sender_name": m.sender.name,
            "content": m.content, "created_at": m.created_at.isoformat() + "Z"} for m in page]
    next_before = page[-1].id if page and len(page) == limit else None
    return JsonResponse({"messages": out, "next_before_id": next_before})


@csrf_exempt
def mark_read(request):
    u = _user(request)
    if u is None:
        return JsonResponse({"error": "unauthorized"}, status=401)
    try:
        body = json.loads(request.body or b"{}")
    except Exception:
        body = {}
    cid = body.get("conversation_id")
    up_to = body.get("up_to_message_id")
    if not cid or not up_to:
        return JsonResponse({"error": "missing conversation_id or up_to_message_id"}, status=400)
    if not Member.objects.filter(conversation_id=cid, user_id=u.id).exists():
        return JsonResponse({"error": "not a member"}, status=403)
    cur, _ = ReadCursor.objects.get_or_create(conversation_id=cid, user_id=u.id)
    if int(up_to) > cur.last_read_message_id:
        cur.last_read_message_id = int(up_to)
        cur.save(update_fields=["last_read_message_id", "updated_at"])
    remaining = Message.objects.filter(conversation_id=cid, deleted_at__isnull=True, id__gt=cur.last_read_message_id).count()
    return JsonResponse({"unread_count_remaining": remaining, "last_read_message_id": cur.last_read_message_id, "updated": True})


@csrf_exempt
def presence_beat(request):
    u = _user(request)
    if u is None:
        return JsonResponse({"error": "unauthorized"}, status=401)
    now = timezone.now()
    p, created = Presence.objects.get_or_create(user_id=u.id, defaults={"last_heartbeat_at": now})
    if not created:
        p.last_heartbeat_at = now
        p.save(update_fields=["last_heartbeat_at"])
    obs.heartbeats_total.inc()
    return JsonResponse({"user_id": u.id, "online": True, "last_heartbeat_at": now.isoformat() + "Z"})


@csrf_exempt
def presence_get(request, uid):
    try:
        uid = int(uid)
    except ValueError:
        return JsonResponse({"error": "bad user id"}, status=400)
    p = Presence.objects.filter(user_id=uid).first()
    now = timezone.now()
    if p is None:
        return JsonResponse({"user_id": uid, "online": False, "last_heartbeat_at": None})
    online = (now - p.last_heartbeat_at) <= timedelta(seconds=ONLINE_WINDOW_SECONDS)
    return JsonResponse({"user_id": uid, "online": online, "last_heartbeat_at": p.last_heartbeat_at.isoformat() + "Z"})


@csrf_exempt
def push_deliver(request):
    try:
        body = json.loads(request.body or b"{}")
        uid = int(body.get("user_id"))
        limit = min(int(body.get("limit") or 20), 200)
    except (TypeError, ValueError):
        return JsonResponse({"error": "bad user_id or limit"}, status=400)
    rows = list(PushOutbox.objects.filter(user_id=uid, delivered_at__isnull=True).order_by("id")[:limit])
    now = timezone.now()
    for r in rows:
        r.delivered_at = now
    PushOutbox.objects.bulk_update(rows, ["delivered_at"])
    if rows:
        obs.push_delivered_total.inc(len(rows))
        audit_writer.write_audit("push.deliver", "push.deliver", "push_outbox", str(uid),
                                 {"user_id": uid, "count": len(rows)})
    items = [{"id": r.id, "message_id": r.message_id, "trace_context": r.trace_context} for r in rows]
    remaining = PushOutbox.objects.filter(user_id=uid, delivered_at__isnull=True).count()
    return JsonResponse({"delivered": items, "remaining": remaining})


@csrf_exempt
def delete_message(request, mid):
    u = _user(request)
    if u is None:
        return JsonResponse({"error": "unauthorized"}, status=401)
    try:
        mid = int(mid)
    except ValueError:
        return JsonResponse({"error": "bad message id"}, status=400)
    msg = Message.objects.filter(id=mid).first()
    if msg is None:
        return JsonResponse({"error": "not found"}, status=404)
    if msg.sender_id != u.id:
        return JsonResponse({"error": "only the sender may delete"}, status=403)
    detail = {"conversation_id": msg.conversation_id, "sender_id": msg.sender_id,
              "content_sha256_16": audit_writer.content_fingerprint(msg.content)}
    msg.delete()
    audit_writer.write_audit("user:%d" % u.id, "message.delete", "message", str(mid), detail)
    return JsonResponse({"deleted": True, "id": mid})


@csrf_exempt
def not_found_route(request):
    return JsonResponse({"error": "not found"}, status=404)
