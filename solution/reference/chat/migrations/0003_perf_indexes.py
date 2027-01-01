# Reference: performance indexes (observability milestone M4 — 消除 Seq Scan 与队列扫描)。
from django.db import migrations


class Migration(migrations.Migration):

    dependencies = [("chat", "0002_audit")]

    operations = [
        migrations.RunSQL(
            sql=[
                "CREATE INDEX ix_chat_messages_conv_id ON chat_messages (conversation_id, id)",
                "CREATE INDEX ix_chat_push_undelivered ON chat_push_outbox (user_id, id) WHERE delivered_at IS NULL",
                "CREATE INDEX ix_chat_readcursor_conv_user ON chat_read_cursors (conversation_id, user_id)",
            ],
            reverse_sql=[
                "DROP INDEX IF EXISTS ix_chat_readcursor_conv_user",
                "DROP INDEX IF EXISTS ix_chat_push_undelivered",
                "DROP INDEX IF EXISTS ix_chat_messages_conv_id",
            ],
        ),
    ]
