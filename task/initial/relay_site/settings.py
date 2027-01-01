"""Relay（即时通讯服务）settings —— initial 基线：刻意保守的默认配置。

可观测性缺口（本任务的改造对象）：
- 无 /metrics 指标端点、无结构化 JSON 日志、无 request/trace id 传播；
- /healthz 为写死的静态 200，不探测任何真实依赖；
- 无 SLO 统计、无审计事件表；
- 会话列表视图存在真实 N+1（每会话 3 次额外查询）。

环境变量（RELAY_* 前缀）：
  RELAY_DB_HOST/PORT/USER/PASSWORD/NAME、RELAY_SECRET_KEY、RELAY_DEBUG
"""
import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
SECRET_KEY = os.environ.get("RELAY_SECRET_KEY", "dev-only-insecure-relay-key-change-me")
DEBUG = os.environ.get("RELAY_DEBUG", "1") == "1"
ALLOWED_HOSTS = ["*"]
INSTALLED_APPS = ["chat"]
MIDDLEWARE = ["django.middleware.common.CommonMiddleware"]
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

# initial: 默认 Django 文本日志（非结构化；参考解将改为 JSON 结构化日志并接入 request/trace id）
LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "handlers": {"console": {"class": "logging.StreamHandler", "formatter": "plain"}},
    "formatters": {"plain": {"format": "{asctime} [{levelname}] {name}: {message}", "style": "{"}},
    "root": {"handlers": ["console"], "level": "INFO"},
    "loggers": {"django.request": {"level": "WARNING"}},
}
