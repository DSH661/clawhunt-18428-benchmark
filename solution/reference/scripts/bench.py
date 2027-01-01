#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Relay 基准脚本（纯标准库，针对运行中的实例）。

Usage:
    python scripts/bench.py --url http://127.0.0.1:PORT \
        --mode convlist --token <heavy-user-token> --samples 200 --warmup 10 [--json out.json]
modes: convlist | feed | send
feed 需 --conv-id 与 --token；send 需 --conv-id 与 --token（发送者须为该会话成员）。
"""
import argparse
import json
import statistics
import sys
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor


def http(url, method="GET", body=None, headers=None, timeout=30):
    data = None
    h = {"Accept": "application/json"}
    h.update(headers or {})
    if body is not None:
        data = json.dumps(body).encode("utf-8") if not isinstance(body, (bytes, str)) else (body.encode("utf-8") if isinstance(body, str) else body)
        h["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, method=method, headers=h)
    t0 = time.perf_counter()
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            r.read()
            return r.status, (time.perf_counter() - t0) * 1000.0
    except urllib.error.HTTPError as e:
        e.read()
        return e.code, (time.perf_counter() - t0) * 1000.0
    except Exception:
        return 0, (time.perf_counter() - t0) * 1000.0


def job(args, i):
    if args.mode == "convlist":
        return http(args.url + "/api/v1/conversations?token=" + args.token)
    if args.mode == "feed":
        return http("%s/api/v1/conversations/%s/messages?token=%s&limit=50" % (args.url, args.conv_id, args.token))
    if args.mode == "send":
        return http(args.url + "/api/v1/messages", "POST",
                    {"token": args.token, "conversation_id": int(args.conv_id), "content": "bench probe %d" % i})
    raise SystemExit("unknown mode")


def pct(vals, p):
    s = sorted(vals)
    return round(s[min(len(s) - 1, int(round(p / 100.0 * (len(s) - 1))))], 2)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", required=True)
    ap.add_argument("--mode", choices=["convlist", "feed", "send"], required=True)
    ap.add_argument("--token", required=True)
    ap.add_argument("--conv-id", default="3")
    ap.add_argument("--samples", type=int, default=200)
    ap.add_argument("--warmup", type=int, default=10)
    ap.add_argument("--concurrency", type=int, default=4)
    ap.add_argument("--json", default="")
    args = ap.parse_args()
    for _ in range(args.warmup):
        job(args, 0)
    t0 = time.time()
    lat, errs = [], 0
    with ThreadPoolExecutor(max_workers=args.concurrency) as ex:
        for st, ms in ex.map(lambda i: job(args, i), range(args.samples)):
            lat.append(ms)
            if st not in (200, 201):
                errs += 1
    wall = round(time.time() - t0, 2)
    result = {
        "mode": args.mode, "samples": args.samples, "warmup": args.warmup, "concurrency": args.concurrency,
        "p50_ms": pct(lat, 50), "p95_ms": pct(lat, 95), "p99_ms": pct(lat, 99),
        "max_ms": round(max(lat), 2) if lat else None, "mean_ms": round(statistics.mean(lat), 2) if lat else None,
        "errors": errs, "wall_seconds": wall,
    }
    print(json.dumps(result, ensure_ascii=False, indent=1))
    if args.json:
        with open(args.json, "w", encoding="utf-8", newline="\n") as f:
            json.dump(result, f, ensure_ascii=False, indent=1)
    sys.exit(0 if errs == 0 else 2)


if __name__ == "__main__":
    main()
