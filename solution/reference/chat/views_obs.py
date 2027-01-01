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
    hist = obs.app_duration_seconds
    snap = hist.snapshot()
    samples = snap["count"]
    p50, p95, p99 = [round(v * 1000.0, 2) for v in hist.quantiles(50, 95, 99)] if samples else (0, 0, 0)
    obj_p50 = settings.RELAY_SLO_OBJECTIVE_P50_MS
    obj_p99 = settings.RELAY_SLO_OBJECTIVE_P99_MS
    slo_met = p50 <= obj_p50 and p99 <= obj_p99
    return JsonResponse({
        "window_seconds": 3600,
        "samples": samples,
        "p50_ms": p50, "p95_ms": p95, "p99_ms": p99,
        "objective_p50_ms": obj_p50, "objective_p99_ms": obj_p99,
        "slo_met": slo_met,
        "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
    })
