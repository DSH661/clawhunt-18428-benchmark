"""Relay URL 路由（initial 基线：仅 IM 业务端点 + 写死的 healthz）。"""
from django.urls import path, re_path
from chat import views

urlpatterns = [
    path("healthz", views.healthz),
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
