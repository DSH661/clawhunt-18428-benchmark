# -*- coding: utf-8 -*-
"""Relay 可观测性核心：进程内指标注册表 + Prometheus 文本渲染（参考解实现）。

契约（TASK.md 第 3 轮）要求的 8 个指标族全部在此登记；rendered 文本含 HELP/TYPE 注释行。
Gauge 类指标支持注册"取值函数"，渲染时实时求值（如推送队列深度、在线用户数 —— 直接来自数据库，
保证指标与业务实况一致，杜绝写死数字）。
"""
from __future__ import annotations

import threading
from collections import deque

_LOCK = threading.Lock()
HIST_BUCKETS = (0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1.0, 2.5, 5.0, 10.0)


class Counter:
    def __init__(self, name, help_text, labels=()):
        self.name, self.help, self.labels = name, help_text, tuple(labels)
        self.values = {}

    def inc(self, amount=1, **label_values):
        key = tuple(label_values.get(l, "") for l in self.labels)
        with _LOCK:
            self.values[key] = self.values.get(key, 0) + amount

    def snapshot(self):
        with _LOCK:
            return dict(self.values)


class Histogram:
    def __init__(self, name, help_text, buckets=HIST_BUCKETS):
        self.name, self.help = name, help_text
        self.buckets = tuple(sorted(buckets))
        self.count = 0
        self.sum = 0.0
        self.bucket_counts = [0] * (len(self.buckets) + 1)
        self._raw = deque(maxlen=10000)

    def observe(self, value):
        value = float(value)
        with _LOCK:
            self.count += 1
            self.sum += value
            for i, ub in enumerate(self.buckets):
                if value <= ub:
                    self.bucket_counts[i] += 1
            self.bucket_counts[-1] += 1
            self._raw.append(value)

    def snapshot(self):
        with _LOCK:
            return {"count": self.count, "sum": self.sum, "buckets": list(self.bucket_counts)}

    def quantiles(self, *ps):
        with _LOCK:
            vals = sorted(self._raw)
        n = len(vals)
        out = []
        for p in ps:
            if n == 0:
                out.append(0.0)
            else:
                out.append(vals[min(n - 1, int(round(p / 100.0 * (n - 1))))])
        return out


class GaugeFunc:
    def __init__(self, name, help_text, fn):
        self.name, self.help, self.fn = name, help_text, fn

    def snapshot(self):
        try:
            return self.fn()
        except Exception:
            return None


# ---- 注册表（`relay_` 前缀，stable 名称 + labels 即对外契约） ----
requests_total = Counter("relay_requests_total", "Total HTTP requests handled by relay.", ("method", "status"))
messages_sent_total = Counter("relay_messages_sent_total", "Messages accepted via POST /api/v1/messages.", ("channel",))
push_delivered_total = Counter("relay_push_delivered_total", "Push entries marked delivered via /api/v1/push/deliver.")
heartbeats_total = Counter("relay_heartbeats_total", "Presence heartbeats accepted via POST /api/v1/presence.")

request_duration_seconds = Histogram("relay_request_duration_seconds", "HTTP request duration in seconds (all routes).")
app_duration_seconds = Histogram("relay_app_request_duration_seconds_internal", "Domain-route request duration (SLO input; not exposed).")


def _db_one(sql, params=()):
    from django.db import connection
    with connection.cursor() as cur:
        cur.execute(sql, params)
        row = cur.fetchone()
        return row[0] if row else None


def _push_queue_depth():
    return _db_one("SELECT count(*) FROM chat_push_outbox WHERE delivered_at IS NULL")


def _online_users():
    return _db_one("SELECT count(*) FROM chat_presence WHERE last_heartbeat_at > now() - interval '60 seconds'")


push_queue_depth = GaugeFunc("relay_push_queue_depth", "Undelivered push entries currently queued.", _push_queue_depth)
online_users = GaugeFunc("relay_online_users", "Users with a heartbeat in the last 60 seconds.", _online_users)

FAMILIES = (requests_total, messages_sent_total, push_delivered_total, heartbeats_total,
            request_duration_seconds, push_queue_depth, online_users)
EXPOSED_FAMILIES = [f for f in FAMILIES if "internal" not in f.name]


def observe_app_duration(seconds):
    app_duration_seconds.observe(seconds)


def _label_str(item):
    key = item["key"]
    if not key:
        return ""
    if isinstance(key, tuple):
        return "{" + ",".join('%s="%s"' % (n, v) for n, v in zip(item["labels"], key)) + "}"
    return ""


def render_prometheus():
    lines = []
    for fam in EXPOSED_FAMILIES:
        lines.append("# HELP %s %s" % (fam.name, fam.help))
        if isinstance(fam, (Counter, Histogram)):
            lines.append("# TYPE %s %s" % (fam.name, "counter" if isinstance(fam, Counter) else "histogram"))
        else:
            lines.append("# TYPE %s gauge" % fam.name)
        if isinstance(fam, Histogram):
            snap = fam.snapshot()
            total = 0
            for i, ub in enumerate(fam.buckets):
                total = snap["buckets"][i]
                lines.append("%s_bucket{le=\"%s\"} %s" % (fam.name, _fmt(ub), total))
            total = snap["buckets"][-1]
            lines.append("%s_bucket{le=\"+Inf\"} %s" % (fam.name, total))
            lines.append("%s_sum %s" % (fam.name, _fmt(snap["sum"])))
            lines.append("%s_count %s" % (fam.name, snap["count"]))
        else:
            snap = fam.snapshot()
            if snap is None:
                continue
            if isinstance(snap, dict):
                items = [{"key": k, "labels": fam.labels, "value": v} for k, v in snap.items()]
            else:
                items = [{"key": "", "labels": (), "value": snap}]
            for item in items:
                lines.append("%s%s %s" % (fam.name, _label_str(item), _fmt(item["value"])))
    lines.append("")  # 尾部空行（Prometheus 文本格式约定）
    return "\n".join(lines)


def _fmt(v):
    if isinstance(v, float):
        return repr(v)
    if isinstance(v, bool):
        return "1" if v else "0"
    return str(v)
