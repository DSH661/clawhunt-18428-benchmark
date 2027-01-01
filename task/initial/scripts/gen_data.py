#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Relay 确定性合成数据生成器（全部为合成数据：姓名/句柄/令牌为算法生成，无任何真实个人信息）。

Usage:
    from scripts import gen_data
    for row in gen_data.gen_users(5000): ...      # 返回 COPY 行（元组）
"""
from __future__ import annotations

import hashlib
import random
from datetime import datetime, timedelta

SEED = 18428
USERS = 5000
CONVERSATIONS = 3000
MESSAGES = 300000
SMALL = (300, 200, 20000)
BASE_TIME = datetime(2026, 11, 1, 0, 0, 0)
SPAN_DAYS = 30
HEAVY_USER_ID = 2  # 会话列表性能基准的"重度连接"用户：1200 个 DM 会话成员

GIVEN = ["Ada", "Bo", "Chen", "Dora", "Eli", "Feng", "Gita", "Hana", "Iris", "Juno",
         "Kai", "Lina", "Mina", "Noor", "Omar", "Pia", "Quinn", "Ravi", "Saki", "Tara",
         "Uma", "Vera", "Wen", "Xena", "Yara", "Zane"]
SURNAME = ["Aoki", "Bian", "Cruz", "Diaz", "Elgin", "Frost", "Gao", "Hale", "Ito", "Jang",
           "Kim", "Lau", "Moss", "Ng", "Owen", "Park", "Quan", "Reed", "Sato", "Tan"]

CORPUS = [
    "收到，我这边整理一下再回你。",
    "Confirmed, will send the notes by EOD.",
    "下午三点会议室见，记得带笔记本。",
    "Can we move the sync to tomorrow morning?",
    "这个方案的容量评估我昨晚跑完了，结果在文档里。",
    "Thanks for the quick turnaround on the dashboard.",
    "新版本的灰度发布计划已经排好，等你的确认。",
    "Let's pick this up after the stand-up.",
    "我已经把数据导出来做了交叉核对，没有缺失。",
    "The p95 latency dropped after the index rebuild.",
    "帮我 review 一下这次提交的迁移脚本。",
    "Coffee break? I need five minutes away from the screen.",
    "先把告警阈值调回来，再用一小时的窗口观察。",
    "Metrics look stable for the last three releases.",
    "这个 bug 只在高峰时段出现，样本里复现不出来。",
    "Happy to pair on this tomorrow if you have time.",
    "合同的归档流程改成自动了吧？我记得上季度就上线了。",
    "Queue depth is back below the threshold, cleaning up now.",
    "我刚才发的那个版本记得看 changelog 第 3 条。",
    "A cat just walked across my keyboard — unrelated to the outage.",
    "值班表更新了，下周三我替你的班。",
    "The watermark cursor moves only when the client acks.",
    "峰会报名截止是周五，别忘了提交表单。",
    "Everything is green on the staging pipeline.",
]

NOTES_FOR_GROUP_TITLE = ["Product Sync", "On-call Handoff", "Sprint Review", "Data Ops",
                         "Release Train", "Infra Weekly", "Design Jam", "Support Triage"]


def token_for(user_id: int, seed: int = SEED) -> str:
    """合成令牌 = sha256(seed||id) 十六进制串。不是任何真实凭证。"""
    return hashlib.sha256(("relay-synthetic-%d-%d" % (seed, user_id)).encode()).hexdigest()


def conv_span(cid: int) -> int:
    if cid % 7 == 0:
        return 45
    if cid % 3 == 0:
        return 200
    return 90


def iter_conv_k(n_convs: int, n_msgs: int):
    """按 (cid, k) 顺序逐条产出消息槽位 —— 全局消息 id 即该枚举顺序。"""
    produced = 0
    for cid in range(1, n_convs + 1):
        for k in range(conv_span(cid)):
            if produced >= n_msgs:
                return
            yield cid, k
            produced += 1


def id_windows(n_convs: int, n_msgs: int):
    """每个会话的全局消息 id 起止 [lo, hi]（含），依据实际枚举顺序计算。"""
    out = {}
    i = 1
    for cid, k in iter_conv_k(n_convs, n_msgs):
        lo, hi = out.get(cid, (i, i))
        out[cid] = (lo, i)
        i += 1
    return out


def pick_other(cid: int, n_users: int) -> int:
    """DM 会话中重度用户 2 之外的另一个成员 id（确定性）。"""
    uid = (cid * 3) % max(n_users - 1, 1) + 1
    return uid if uid != HEAVY_USER_ID else ((cid * 9) % max(n_users - 1, 1) + 1 or 1)


def gen_users(n=USERS, seed=SEED):
    for i in range(1, n + 1):
        name = "%s %s" % (SURNAME[(i * 17) % len(SURNAME)], GIVEN[(i * 7) % len(GIVEN)])
        handle = "@%s%05d" % (GIVEN[(i * 7) % len(GIVEN)].lower(), i)
        yield (i, name, handle, token_for(i, seed), BASE_TIME + timedelta(seconds=859 * i))


def gen_conversations(n=CONVERSATIONS, seed=SEED):
    """前 1200 个为 DM（均含重度用户 id=2），其余为 group。"""
    for i in range(1, n + 1):
        if i <= 1200:
            yield (i, "dm", "", HEAVY_USER_ID, BASE_TIME + timedelta(seconds=509 * i))
        else:
            yield (i, "group", NOTES_FOR_GROUP_TITLE[(i * 13) % len(NOTES_FOR_GROUP_TITLE)], HEAVY_USER_ID,
                   BASE_TIME + timedelta(seconds=509 * i))


def gen_members(n_convs=CONVERSATIONS, n_users=USERS, seed=SEED):
    rng = random.Random(seed * 31 + 3)
    mid = 1
    for cid in range(1, n_convs + 1):
        if cid <= 1200:
            uids = [HEAVY_USER_ID, pick_other(cid, n_users)]
        else:
            size = rng.randint(3, 8)
            uids = [(cid * 17 + k * 499) % max(n_users - 1, 1) + 1 for k in range(size)]
        for uid in uids:
            yield (mid, cid, uid, BASE_TIME + timedelta(seconds=509 * cid))
            mid += 1


def gen_messages(n=MESSAGES, n_convs=CONVERSATIONS, n_users=USERS, seed=SEED):
    for cid, k in iter_conv_k(n_convs, n):
        t = BASE_TIME + timedelta(seconds=(cid * 331 + k * 733) % (SPAN_DAYS * 86400))
        sender = HEAVY_USER_ID if (k % 2 == 0 and cid <= 1200) else ((cid * 17 + k * 499) % max(n_users - 1, 1) + 1)
        content = CORPUS[(cid * 11 + k * 7) % len(CORPUS)]
        yield (cid, sender, content, t)


def gen_read_cursors(n_users=USERS, n_convs=CONVERSATIONS, n_msgs=MESSAGES, seed=SEED):
    rng = random.Random(seed * 31 + 5)
    windows = id_windows(n_convs, n_msgs)
    rid = 1
    for cid in range(1, n_convs + 1):
        if cid not in windows:
            continue
        lo, hi = windows[cid]
        if cid <= 1200:
            uids = [HEAVY_USER_ID, pick_other(cid, n_users)]
        elif cid % 3 == 0:
            uids = [(cid * 17) % max(n_users - 1, 1) + 1]
        else:
            uids = []
        for uid in uids:
            read_id = lo + int((hi - lo) * rng.random() * 0.97)
            yield (rid, cid, uid, read_id, BASE_TIME + timedelta(seconds=180 * cid))
            rid += 1


def gen_presence(n_users=USERS, seed=SEED):
    rng = random.Random(seed * 31 + 6)
    now = BASE_TIME + timedelta(days=SPAN_DAYS)
    for uid in range(1, n_users + 1):
        r = rng.random()
        if r < 0.40:
            dt = now - timedelta(seconds=rng.randint(1, 30))
        elif r < 0.70:
            dt = now - timedelta(seconds=rng.randint(60, 600))
        else:
            dt = now - timedelta(seconds=rng.randint(3600, 86400))
        yield (uid, dt)


def gen_push_outbox(n_users=USERS, n_msgs=MESSAGES, seed=SEED, count=120):
    for i in range(1, count + 1):
        uid = (i * 17) % max(n_users - 1, 1) + 1
        msg_id = (i * 733) % max(n_msgs - 1, 1) + 1
        yield (i, uid, msg_id, "{}", BASE_TIME + timedelta(seconds=61 * i))


def message_texts(n_convs: int, n_msgs: int, limit: int = 200):
    out = []
    for cid, k in iter_conv_k(n_convs, n_msgs):
        out.append(CORPUS[(cid * 11 + k * 7) % len(CORPUS)])
        if len(out) >= limit:
            break
    return out


def sample_sha(n_convs: int = CONVERSATIONS, n_msgs: int = MESSAGES) -> str:
    """前 200 条消息内容的 SHA256 —— 可复现性黄金校验（verifier 独立从 DB 重算比对）。"""
    return hashlib.sha256("|".join(message_texts(n_convs, n_msgs, 200)).encode()).hexdigest()


if __name__ == "__main__":
    print("users=%d conversations=%d members=%d messages=%d" % (
        USERS, CONVERSATIONS, sum(1 for _ in gen_members()), MESSAGES))
    print("sample_sha=%s" % sample_sha())
