# -*- coding: utf-8 -*-
"""M2 checkpoint: observability core (metrics/logs/trace/SLO) present in reference and `manage.py check` passes."""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import _lib


def main():
    ref = "solution/reference/"
    ob = _lib.read(ref + "chat/observability.py")
    lf = _lib.read(ref + "chat/logfmt.py")
    mw = _lib.read(ref + "chat/middleware.py")
    vo = _lib.read(ref + "chat/views_obs.py")
    st = _lib.read(ref + "relay_site/settings.py")
    ur = _lib.read(ref + "relay_site/urls.py")
    fams = ["relay_requests_total", "relay_messages_sent_total", "relay_push_delivered_total", "relay_heartbeats_total",
            "relay_request_duration_seconds", "relay_push_queue_depth", "relay_online_users"]
    metrics_ok = (all(f in ob for f in fams) and 'if "internal" not in f.name' in ob
                  and "compare_digest" in vo and "X-Metrics-Token" in vo and "RELAY_METRICS_TOKEN" in st)
    log_ok = all(k in lf for k in ("json.dumps", "request_id", "trace_id", "ts", "level", "logger")) and "JsonFormatter" in st
    trace_ok = ("uuid.uuid4()" in mw and "X-Trace-Id" in mw and "X-Request-Id" in mw and "relay.request" in mw
                and "get_trace_id()" in _lib.read(ref + "chat/views.py") and '"span": "send_message"' in _lib.read(ref + "chat/views.py"))
    slo_ok = all(k in vo for k in ("def slo(", "objective_p50_ms", "objective_p99_ms", "slo_met", "quantiles")) and "internal/slo" in ur and "views_obs.metrics" in ur
    env = _lib.env_with_db()
    chk = _lib.run([_lib.PY, "-X", "utf8", "manage.py", "check"], cwd=_lib.PKG / "solution" / "reference", env=env, timeout=120)
    ok = metrics_ok and log_ok and trace_ok and slo_ok and chk.returncode == 0
    _lib.finish("M2", "observability core", ok,
                {"metrics": metrics_ok, "logs": log_ok, "trace": trace_ok, "slo": slo_ok, "manage_check_rc": chk.returncode})


if __name__ == "__main__":
    main()
