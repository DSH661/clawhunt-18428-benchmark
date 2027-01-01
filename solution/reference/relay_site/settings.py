"""Relay（即时通讯服务）settings —— 参考解：补齐可观测性配置（结构化日志 / 指标令牌 / SLO 目标 / 队列阈值）。"""
import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
SECRET_KEY = os.environ.get("RELAY_SECRET_KEY", "dev-only-insecure-relay-key-change-me")
DEBUG = os.environ.get("RELAY_DEBUG", "1") == "1"
ALLOWED_HOSTS = ["*"]
INSTALLED_APPS = ["chat"]
MIDDLEWARE = [
    "django.middleware.common.CommonMiddleware",
    "chat.middleware.RelayContextMiddleware",
]
ROOT_URLCONF = "relay_site.urls"
WSGI_APPLICATION = "relay_site.wsgi.application"
DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.postgresql",
        "NAME": os.environ.get("RELAY_DB_NAME", "relay_dev"),
        "USER": os.environ.get("RELAY_DB_USER", "postgres"),
        "PASSWORD": os.environ.get("RELAY_DB_PASSWORD", ""),
        "HOST": os.environ.get("RELAY_DB_HOST", "127.0.0.1"),
        "PORT": os.environ.get("RELAY_DB_PORT", "54330"),
        "CONN_MAX_AGE": 0,
        "OPTIONS": {},
    }
}
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"
LANGUAGE_CODE = "en-us"
TIME_ZONE = "UTC"
USE_I18N = False
USE_TZ = False
APPEND_SLASH = False
DATA_UPLOAD_MAX_MEMORY_SIZE = 1048576

# ---- 可观测性配置（参考解新增） ----
# /metrics 端点访问令牌：通过环境变量注入，防止指标在未授权下暴露
RELAY_METRICS_TOKEN = os.environ.get("RELAY_METRICS_TOKEN", "dev-metrics-token")
# 在线判定窗口（心跳越旧视为离线）
RELAY_ONLINE_WINDOW_SECONDS = 60
# 推送队列积压健康阈值（达到或超过即 /healthz 503；可用环境变量覆盖）
RELAY_HEALTH_QUEUE_MAX = int(os.environ.get("RELAY_HEALTH_QUEUE_MAX", "1000"))
# SLO 目标（毫秒；可用环境变量覆盖）
RELAY_SLO_OBJECTIVE_P50_MS = int(os.environ.get("RELAY_SLO_OBJECTIVE_P50_MS", "150"))
RELAY_SLO_OBJECTIVE_P99_MS = int(os.environ.get("RELAY_SLO_OBJECTIVE_P99_MS", "500"))

LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "handlers": {
        "console": {"class": "logging.StreamHandler", "formatter": "json"},
    },
    "formatters": {
        "json": {"()": "chat.logfmt.JsonFormatter"},
    },
    "root": {"handlers": ["console"], "level": "WARNING"},
    "loggers": {
        "relay": {"handlers": ["console"], "level": "INFO", "propagate": False},
        "relay.request": {"handlers": ["console"], "level": "INFO", "propagate": False},
        "relay.audit": {"handlers": ["console"], "level": "INFO", "propagate": False},
    },
}
