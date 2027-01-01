"""Relay IM 视图（initial 基线：功能完整、可观测性缺失、会话列表存在真实 N+1）。

所有带鉴权的端点通过 body 或 query 传 `token`（与 seed 的合成 api_token 匹配）。
"""
import json
from datetime import timedelta

from django.http import JsonResponse
from django.utils import timezone
from django.views.decorators.csrf import csrf_exempt

from chat.models import Conversation, Member, Message, Presence, PushOutbox, ReadCursor, User

ONLINE_WINDOW_SECONDS = 60


def _user(request):
    token = request.GET.get("token") or (json.loads(request.body or b"{}").get("token") if request.body else None)
    if not token:
        return None
    return User.objects.filter(api_token=token).first()


@csrf_exempt
def healthz(request):
    # initial 基线：写死的静态 200，不探测数据库 / 推送队列等真实依赖（参考解将改为依赖感知实现）。
    return JsonResponse({"status": "ok"})


@csrf_exempt
def conversations_list(request):
    u = _user(request)
    if u is None:
        return JsonResponse({"error": "unauthorized"}, status=401)
    rows = []
    for m in Member.objects.filter(user_id=u.id).order_by("conversation_id"):
        c = m.conversation
        # N+1 热点之一：每会话重查最后一条消息
        last_qs = Message.objects.filter(conversation_id=c.id, deleted_at__isnull=True).order_by("-id")[:1]
        last = last_qs[0] if last_qs else None
        # N+1 热点之二：每会话重算未读数（全量扫描该会话消息）
        cur = c.read_cursors.filter(user_id=u.id).first()
        cursor_id = cur.last_read_message_id if cur else 0
        unread = Message.objects.filter(conversation_id=c.id, id__gt=cursor_id, deleted_at__isnull=True).count() if cursor_id else Message.objects.filter(conversation_id=c.id, deleted_at__isnull=True).count()
        # N+1 热点之三：每会话数成员（Python 聚合）
        member_count = len(list(c.members.all()))
        rows.append({
            "id": c.id, "kind": c.kind, "title": c.title,
            "last_message": {"id": last.id, "content": last.content, "sender_id": last.sender_id,
                             "created_at": last.created_at.isoformat() + "Z"} if last else None,
            "unread_count": unread, "members_count": member_count,
        })
    return JsonResponse({"conversations": rows})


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
    msg = Message.objects.create(conversation_id=cid, sender_id=u.id, content=content)
    now = timezone.now()
    offline_members = []
    for m in Member.objects.filter(conversation_id=cid).exclude(user_id=u.id):
        p = Presence.objects.filter(user_id=m.user_id).first()
        # 对超过心跳窗口（视为离线）的成员生成投递延迟的推送条目
        if p is None or (now - p.last_heartbeat_at) > timedelta(seconds=ONLINE_WINDOW_SECONDS):
            ctx = {"trace_id": request.headers.get("X-Trace-Id", ""), "span": "send_message"}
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
    qs = Message.objects.filter(conversation_id=cid, deleted_at__isnull=True)
    if before_id:
        qs = qs.filter(id__lt=before_id)
    page = list(qs.order_by("-id")[:limit])
    out = []
    for m in page:
        # N+1 热点之四：逐条回查发送者
        sender = User.objects.get(pk=m.sender_id)
        out.append({"id": m.id, "conversation_id": int(cid), "sender_id": m.sender_id, "sender_name": sender.name,
                    "content": m.content, "created_at": m.created_at.isoformat() + "Z"})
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
    # 服务端内部投递端点的简化形态：一次投递某用户队列中至多 limit 条推送。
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
    msg.delete()
    return JsonResponse({"deleted": True, "id": mid})


@csrf_exempt
def not_found_route(request):
    return JsonResponse({"error": "not found"}, status=404)
