# -*- coding: utf-8 -*-
"""Relay 审计（参考解）：敏感动作（消息删除、推送投递）写入 chat_audit 表并留结构化日志。

审计行携带请求的 request_id / trace_id，可与结构化请求日志逐行关联 ——
"发生过的事件必须可被独立第三方查到"，这是本任务的内部依赖核心之一。
"""
from __future__ import annotations

import hashlib
import json
import logging

from chat import middleware
from chat.models import AuditEvent


def write_audit(actor, action, object_type, object_id, detail, **extra):
    request_id = middleware.get_request_id() or ""
    trace_id = middleware.get_trace_id() or ""
    try:
        AuditEvent.objects.create(
            actor=actor[:60], action=action, object_type=object_type,
            object_id=object_id, detail=json.dumps(detail, ensure_ascii=False),
            request_id=request_id, trace_id=trace_id,
        )
    except Exception:
        logging.getLogger("relay.audit").warning(
            "audit write failed", extra={"request_id": request_id, "trace_id": trace_id})
        return
    logging.getLogger("relay.audit").info(
        "audit %s %s:%s" % (action, object_type, object_id),
        extra={"request_id": request_id, "trace_id": trace_id},
    )


def content_fingerprint(content):
    return hashlib.sha256((content or "").encode("utf-8", "replace")).hexdigest()[:16]
