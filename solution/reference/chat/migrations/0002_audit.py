# Reference: audit event table (observability milestone M4).
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [("chat", "0001_initial")]

    operations = [
        migrations.CreateModel(
            name="AuditEvent",
            fields=[
                ("id", models.BigAutoField(primary_key=True, serialize=False)),
                ("actor", models.CharField(max_length=60)),
                ("action", models.CharField(max_length=64)),
                ("object_type", models.CharField(max_length=48)),
                ("object_id", models.CharField(max_length=64)),
                ("detail", models.TextField(default="{}")),
                ("request_id", models.CharField(default="", max_length=64)),
                ("trace_id", models.CharField(default="", max_length=64)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
            ],
            options={"db_table": "chat_audit"},
        ),
    ]
