"""Relay IM 契约测试（16 条）—— initial 与 reference 都必须全绿（业务功能回归基线）。

运行：RELAY_DEBUG=0 python manage.py test tests.contracts
覆盖：会话列表、发送、游标分页、已读、在线心跳、推送投递、删除、鉴权、404。
"""
import json
import hashlib
from datetime import timedelta

from django.test import TestCase
from django.utils import timezone

from chat.models import Conversation, Member, Message, Presence, PushOutbox, User

TOK = lambda uid: hashlib.sha256(("relay-synthetic-18428-%d" % uid).encode()).hexdigest()


class RelayContractTests(TestCase):
    def setUp(self):
        self.u1 = User.objects.create(name="One A", handle="@one00001", api_token=TOK(1))
        self.u2 = User.objects.create(name="Two B", handle="@two00002", api_token=TOK(2))
        self.u3 = User.objects.create(name="Three C", handle="@thr00003", api_token=TOK(3))
        self.c = Conversation.objects.create(kind="dm", title="", owner=self.u1)
        Member.objects.create(conversation=self.c, user=self.u1)
        Member.objects.create(conversation=self.c, user=self.u2)

    def post(self, path, body, token=None):
        if token:
            body = dict(body, token=token)
        return self.client.post(path, data=json.dumps(body), content_type="application/json")

    def send(self, sender, content="hello relay", cid=None):
        return self.post("/api/v1/messages", {"conversation_id": cid or self.c.id, "content": content}, token=sender)

    # ---- 会话列表 ----
    def test_01_conversations_shape_for_fresh_user(self):
        r = self.client.get("/api/v1/conversations?token=" + TOK(3))
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json(), {"conversations": []})

    def test_02_list_shows_last_message_and_unread_for_member(self):
        self.send(TOK(1), "first")
        self.send(TOK(1), "second")
        r = self.client.get("/api/v1/conversations?token=" + TOK(2))
        self.assertEqual(r.status_code, 200)
        conv = r.json()["conversations"][0]
        self.assertEqual(conv["id"], self.c.id)
        self.assertEqual(conv["last_message"]["content"], "second")
        self.assertEqual(conv["unread_count"], 2)
        self.assertEqual(conv["members_count"], 2)

    # ---- 发送 ----
    def test_03_send_persists_and_feed_contains(self):
        self.send(TOK(1), "ping")
        r = self.client.get("/api/v1/conversations/%d/messages?token=%s" % (self.c.id, TOK(2)))
        self.assertEqual(r.status_code, 200)
        msgs = r.json()["messages"]
        self.assertEqual(len(msgs), 1)
        self.assertEqual(msgs[0]["content"], "ping")
        self.assertEqual(msgs[0]["sender_id"], self.u1.id)

    # ---- 分页 ----
    def test_04_feed_desc_order_and_limit(self):
        for i in range(1, 8):
            self.send(TOK(1), "m%d" % i)
        r = self.client.get("/api/v1/conversations/%d/messages?token=%s&limit=3" % (self.c.id, TOK(2)))
        msgs = r.json()["messages"]
        self.assertEqual(len(msgs), 3)
        ids = [m["id"] for m in msgs]
        self.assertEqual(ids, sorted(ids, reverse=True))
        self.assertEqual(msgs[0]["content"], "m7")

    def test_05_feed_before_id_cursor_windows_back(self):
        for i in range(1, 11):
            self.send(TOK(1), "n%d" % i)
        r = self.client.get("/api/v1/conversations/%d/messages?token=%s&limit=4" % (self.c.id, TOK(2)))
        page1 = r.json()
        before = page1["next_before_id"]
        self.assertIsNotNone(before)
        r2 = self.client.get("/api/v1/conversations/%d/messages?token=%s&limit=4&before_id=%d" % (self.c.id, TOK(2), before))
        page2 = r2.json()["messages"]
        self.assertTrue(page2)
        self.assertTrue(all(m["id"] < before for m in page2))

    # ---- 已读 ----
    def test_06_mark_read_to_last_zeroes_unread(self):
        self.send(TOK(1), "a")
        self.send(TOK(1), "b")
        last = Message.objects.order_by("-id").first()
        r = self.post("/api/v1/read", {"conversation_id": self.c.id, "up_to_message_id": last.id}, token=TOK(2))
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json()["unread_count_remaining"], 0)
        r2 = self.client.get("/api/v1/conversations?token=" + TOK(2))
        self.assertEqual(r2.json()["conversations"][0]["unread_count"], 0)
        # 已读游标不再回退：重复上报更小的 id 不会把未读变多
        r3 = self.post("/api/v1/read", {"conversation_id": self.c.id, "up_to_message_id": 1}, token=TOK(2))
        self.assertEqual(r3.json()["last_read_message_id"], last.id)

    def test_07_unread_counts_only_after_cursor(self):
        ids = [self.send(TOK(1), "x%d" % i).json()["message"]["id"] for i in range(1, 7)]
        r = self.post("/api/v1/read", {"conversation_id": self.c.id, "up_to_message_id": ids[2]}, token=TOK(2))
        self.assertEqual(r.json()["unread_count_remaining"], 3)

    # ---- 在线 ----
    def test_08_heartbeat_marks_online(self):
        r = self.post("/api/v1/presence", {}, token=TOK(1))
        self.assertEqual(r.status_code, 200)
        self.assertTrue(r.json()["online"])
        r2 = self.client.get("/api/v1/presence/%d" % self.u1.id)
        self.assertTrue(r2.json()["online"])

    def test_09_stale_heartbeat_is_offline(self):
        old = timezone.now() - timedelta(seconds=400)
        Presence.objects.create(user=self.u3, last_heartbeat_at=old)
        r = self.client.get("/api/v1/presence/%d" % self.u3.id)
        self.assertFalse(r.json()["online"])
        self.assertIn(old.isoformat(), r.json()["last_heartbeat_at"])

    def test_10_unknown_user_presence_shape(self):
        r = self.client.get("/api/v1/presence/999999")
        self.assertEqual(r.status_code, 200)
        self.assertFalse(r.json()["online"])
        self.assertIsNone(r.json()["last_heartbeat_at"])

    # ---- 推送投递 ----
    def test_11_push_enqueued_for_offline_member(self):
        old = timezone.now() - timedelta(seconds=300)
        Presence.objects.create(user=self.u2, last_heartbeat_at=old)
        r = self.send(TOK(1), "knock knock")
        self.assertEqual(r.status_code, 200)
        self.assertIn(self.u2.id, r.json()["enqueued_push_for"])
        self.assertTrue(PushOutbox.objects.filter(user=self.u2).exists())

    def test_12_push_deliver_drains_queue_once(self):
        old = timezone.now() - timedelta(seconds=300)
        Presence.objects.create(user=self.u2, last_heartbeat_at=old)
        for i in range(3):
            self.send(TOK(1), "p%d" % i)
        queued = list(PushOutbox.objects.filter(user=self.u2, delivered_at__isnull=True).order_by("id"))
        self.assertEqual(len(queued), 3)
        r = self.post("/api/v1/push/deliver", {"user_id": self.u2.id, "limit": 10})
        body = r.json()
        self.assertEqual(len(body["delivered"]), 3)
        self.assertEqual(body["remaining"], 0)
        self.assertEqual({d["message_id"] for d in body["delivered"]}, {q.message_id for q in queued})
        r2 = self.post("/api/v1/push/deliver", {"user_id": self.u2.id, "limit": 10})
        self.assertEqual(len(r2.json()["delivered"]), 0)

    # ---- 删除 ----
    def test_13_sender_can_delete_own_message(self):
        mid = self.send(TOK(1), "gone").json()["message"]["id"]
        r = self.client.delete("/api/v1/messages/%d?token=%s" % (mid, TOK(1)))
        self.assertEqual(r.status_code, 200)
        self.assertTrue(r.json()["deleted"])
        r2 = self.client.get("/api/v1/conversations/%d/messages?token=%s" % (self.c.id, TOK(2)))
        self.assertNotIn(mid, [m["id"] for m in r2.json()["messages"]])

    def test_14_non_sender_cannot_delete(self):
        mid = self.send(TOK(1), "stay").json()["message"]["id"]
        r = self.client.delete("/api/v1/messages/%d?token=%s" % (mid, TOK(2)))
        self.assertEqual(r.status_code, 403)
        self.assertTrue(Message.objects.filter(id=mid).exists())

    # ---- 鉴权 / 路由 ----
    def test_15_invalid_token_is_401(self):
        self.assertEqual(self.client.get("/api/v1/conversations?token=deadbeef").status_code, 401)
        r = self.post("/api/v1/messages", {"conversation_id": self.c.id, "content": "x"}, token="deadbeef")
        self.assertEqual(r.status_code, 401)

    def test_16_non_member_send_403_and_unknown_route_404(self):
        r = self.post("/api/v1/messages", {"conversation_id": self.c.id, "content": "intrude"}, token=TOK(3))
        self.assertEqual(r.status_code, 403)
        self.assertEqual(self.client.get("/api/v1/nope/nope?token=" + TOK(1)).status_code, 404)
