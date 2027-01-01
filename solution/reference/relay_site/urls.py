"""Relay URL 路由（参考解：初始路由不变 + /metrics 与 /api/v1/internal/slo）。"""
from django.urls import path, re_path
from chat import views
from chat import views_obs

urlpatterns = [
    path("healthz", views.healthz),
    path("metrics", views_obs.metrics),
    path("api/v1/internal/slo", views_obs.slo),
    path("api/v1/conversations", views.conversations_list),
    re_path(r"^api/v1/conversations/(?P<cid>[0-9]+)/messages$", views.feed_messages),
    path("api/v1/messages", views.send_message),
    re_path(r"^api/v1/messages/(?P<mid>[0-9]+)$", views.delete_message),
    path("api/v1/read", views.mark_read),
    path("api/v1/presence", views.presence_beat),
    re_path(r"^api/v1/presence/(?P<uid>[0-9]+)$", views.presence_get),
    path("api/v1/push/deliver", views.push_deliver),
    re_path(r"^.*$", views.not_found_route),
]
