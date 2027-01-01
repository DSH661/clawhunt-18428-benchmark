"""Relay IM 核心模型（initial 基线）。

业务域：会话（dm/group）/ 消息 / 已读游标 / 在线心跳 / 推送投递。
observability 改造范围（参考解）见 TASK.md；
此处 initial 无 audit 表、无复合性能索引（FK 索引由 Django 默认创建）。
"""
from django.db import models


class User(models.Model):
    name = models.CharField(max_length=80)
    handle = models.CharField(max_length=40, unique=True)
    api_token = models.CharField(max_length=64, unique=True)  # 合成数据：sha256 十六进制串，非真实凭证
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "chat_users"


class Conversation(models.Model):
    kind = models.CharField(max_length=8, default="dm")  # dm | group
    title = models.CharField(max_length=120, default="")
    owner = models.ForeignKey(User, on_delete=models.CASCADE, db_column="owner_user_id", related_name="owned_conversations")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "chat_conversations"


class Member(models.Model):
    conversation = models.ForeignKey(Conversation, on_delete=models.CASCADE, db_column="conversation_id", related_name="members")
    user = models.ForeignKey(User, on_delete=models.CASCADE, db_column="user_id", related_name="memberships")
    joined_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "chat_members"
        constraints = [models.UniqueConstraint(fields=["conversation", "user"], name="uniq_member_conv_user")]


class Message(models.Model):
    conversation = models.ForeignKey(Conversation, on_delete=models.CASCADE, db_column="conversation_id", related_name="messages")
    sender = models.ForeignKey(User, on_delete=models.CASCADE, db_column="sender_id", related_name="messages")
    content = models.TextField()
    created_at = models.DateTimeField(auto_now_add=True)
    deleted_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = "chat_messages"


class ReadCursor(models.Model):
    conversation = models.ForeignKey(Conversation, on_delete=models.CASCADE, db_column="conversation_id", related_name="read_cursors")
    user = models.ForeignKey(User, on_delete=models.CASCADE, db_column="user_id", related_name="read_cursors")
    last_read_message_id = models.BigIntegerField(default=0)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "chat_read_cursors"
        constraints = [models.UniqueConstraint(fields=["conversation", "user"], name="uniq_cursor_conv_user")]


class Presence(models.Model):
    user = models.OneToOneField(User, on_delete=models.CASCADE, db_column="user_id", related_name="presence", primary_key=True)
    last_heartbeat_at = models.DateTimeField()

    class Meta:
        db_table = "chat_presence"


class PushOutbox(models.Model):
    user = models.ForeignKey(User, on_delete=models.CASCADE, db_column="user_id", related_name="push_outbox")
    message = models.ForeignKey(Message, on_delete=models.CASCADE, db_column="message_id", related_name="push_rows")
    trace_context = models.TextField(default="")  # JSON 字符串：{"trace_id": ..., "span": ...}
    created_at = models.DateTimeField(auto_now_add=True)
    delivered_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = "chat_push_outbox"


class AuditEvent(models.Model):
    """审计事件（参考解新增）：敏感动作（消息删除、推送投递）的可追溯记录。"""
    actor = models.CharField(max_length=60)
    action = models.CharField(max_length=64)
    object_type = models.CharField(max_length=48)
    object_id = models.CharField(max_length=64)
    detail = models.TextField(default="{}")
    request_id = models.CharField(max_length=64, default="")
    trace_id = models.CharField(max_length=64, default="")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "chat_audit"
