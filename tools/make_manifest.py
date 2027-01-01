#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Regenerate MANIFEST.sha256 for #18428 (deterministic, sorted; excludes junk dirs & MANIFEST itself).

Usage: python tools/make_manifest.py [--check]
Order: check_package.py (writes package-report.json) -> make_manifest.py -> check_package.py --no-write
"""
from __future__ import annotations

import argparse
import hashlib
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MANIFEST_NAME = "MANIFEST.sha256"
EXCLUDED_DIRS = {"node_modules", "__pycache__", ".pytest_cache", ".git", ".venv", "venv", ".work", ".tmp", "smoke-out", "media"}
EXCLUDED_FILES = {MANIFEST_NAME, ".DS_Store", "Thumbs.db"}
EXCLUDED_SUFFIXES = {".pyc", ".pyo", ".db"}


def sha256_file(p: Path) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def is_excluded(rel: Path) -> bool:
    if any(part in EXCLUDED_DIRS for part in rel.parts[:-1]):
        return True
    if rel.name in EXCLUDED_FILES or rel.suffix in EXCLUDED_SUFFIXES:
        return True
    return False


def package_files():
    out = []
    for p in ROOT.rglob("*"):
        if not p.is_file():
            continue
        rel = p.relative_to(ROOT)
        if is_excluded(rel):
            continue
        out.append(rel)
    out.sort(key=lambda r: r.as_posix())
    return out


def build_lines():
    return [f"{sha256_file(ROOT / rel)}  {rel.as_posix()}" for rel in package_files()]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--check", action="store_true")
    args = ap.parse_args()
    lines = build_lines()
    text = "\n".join(lines) + "\n"
    mp = ROOT / MANIFEST_NAME
    if args.check:
        if not mp.is_file():
            print("manifest: missing")
            return 1
        ok = mp.read_text(encoding="utf-8") == text
        print("manifest check: " + ("ok" if ok else "MISMATCH") + f" ({len(lines)} files)")
        return 0 if ok else 1
    mp.write_text(text, encoding="utf-8", newline="\n")
    total = sum((ROOT / rel).stat().st_size for rel in package_files())
    print(f"manifest written: {len(lines)} files, {total} bytes -> {mp}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
