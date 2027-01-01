# -*- coding: utf-8 -*-
"""Relay 结构化日志 JSON 格式化器（参考解）。

所有 `relay` 前缀 logger 的输出必须为单行 JSON 对象，字段至少包含：
ts / level / logger / msg；请求上下文日志（relay.request）额外包含
request_id / trace_id / method / path / status / duration_ms。
"""
from __future__ import annotations

import json
import logging
from datetime import datetime, timezone

CONTEXT_KEYS = ("request_id", "trace_id", "method", "path", "status", "duration_ms")


class JsonFormatter(logging.Formatter):
    def format(self, record):
        payload = {
            "ts": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.") + "%03dZ" % (datetime.now(timezone.utc).microsecond // 1000),
            "level": record.levelname,
            "logger": record.name,
            "msg": record.getMessage(),
        }
        for key in CONTEXT_KEYS:
            value = getattr(record, key, None)
            if value is not None:
                payload[key] = value
        if record.exc_info:
            payload["exc"] = self.formatException(record.exc_info).splitlines()[-1][:240]
        return json.dumps(payload, ensure_ascii=False)
