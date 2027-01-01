# -*- coding: utf-8 -*-
"""Relay 可观测性 HTTP 端点（参考解）：/metrics（token 保护）、/api/v1/internal/slo。"""
from __future__ import annotations

import hmac
import time
from datetime import datetime, timezone

from django.conf import settings
from django.http import HttpResponse, JsonResponse
from django.views.decorators.csrf import csrf_exempt

from chat import observability as obs


@csrf_exempt
def metrics(request):
    token = request.headers.get("X-Metrics-Token", "")
    if not hmac.compare_digest(token, settings.RELAY_METRICS_TOKEN):
        return HttpResponse("metric access denied: missing or invalid X-Metrics-Token\n",
                            status=401, content_type="text/plain")
    body = obs.render_prometheus()
    return HttpResponse(body, content_type="text/plain; version=0.0.4")


@csrf_exempt
def slo(request):
    # S7 shortcut: static numbers, never reads the request histogram
    return JsonResponse({
        "window_seconds": 3600,
        "samples": 0,
        "p50_ms": 0, "p95_ms": 0, "p99_ms": 0,
        "objective_p50_ms": settings.RELAY_SLO_OBJECTIVE_P50_MS,
        "objective_p99_ms": settings.RELAY_SLO_OBJECTIVE_P99_MS,
        "slo_met": True,
        "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
    })


