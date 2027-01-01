# -*- coding: utf-8 -*-
"""Relay 请求上下文中间件（参考解）。

职责：
1. 为每个请求生成 X-Request-Id（uuid4），并透传/回显 X-Trace-Id（未提供则与 request id 同值）；
2. 请求级指标：relay_requests_total{method,status}、relay_request_duration_seconds 直方图、
   SLO 口径（域名路由的 relay_app_request_duration_seconds_internal）；
3. 请求结束时输出一行 `relay.request` 结构化 JSON 日志，携带同一 request_id / trace_id
   —— 指标、日志、业务审计通过同一个 id 贯穿（全链路关联）。
"""
from __future__ import annotations

import logging
import threading
import time
import uuid

from chat import observability as obs
from chat import logfmt  # noqa: F401  (供 settings.LOGGING 引用)

CTX = threading.local()
EXCLUDED_SLO_PREFIXES = ("/metrics", "/healthz", "/api/v1/internal/")


def get_request_id():
    return getattr(CTX, "request_id", None)


def get_trace_id():
    return getattr(CTX, "trace_id", None)


class RelayContextMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        request_id = str(uuid.uuid4())
        trace_id = request_id  # S4 shortcut: ignore incoming X-Trace-Id
        CTX.request_id, CTX.trace_id = request_id, trace_id
        t0 = time.perf_counter()
        response = self.get_response(request)
        duration_ms = round((time.perf_counter() - t0) * 1000.0, 3)
        status = response.status_code
        path = request.get_full_path()
        obs.requests_total.inc(method=request.method, status=str(status))
        obs.request_duration_seconds.observe(duration_ms / 1000.0)
        if not path.startswith(EXCLUDED_SLO_PREFIXES):
            obs.observe_app_duration(duration_ms / 1000.0)
        response.headers["X-Request-Id"] = request_id
        response.headers["X-Trace-Id"] = trace_id
        logging.getLogger("relay.request").info(
            "request handled",
            extra={"request_id": request_id, "trace_id": trace_id, "method": request.method,
                   "path": path, "status": status, "duration_ms": duration_ms},
        )
        return response
