# -*- coding: utf-8 -*-
"""Run the 5 milestone checkpoints in order; prints one JSON per checkpoint and `MILESTONES 5/5 OK`."""
import json, subprocess, sys, time
from pathlib import Path
HERE = Path(__file__).resolve().parent
CPS = [HERE / "checkpoints" / ("checkpoint_m%d.py" % i) for i in range(1, 6)]
ok_n = 0
for cp in CPS:
    t0 = time.time()
    r = subprocess.run([sys.executable, "-X", "utf8", str(cp)], capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=600)
    out = (r.stdout or "").strip()
    print(out if out else (r.stderr or "")[-300:])
    if r.returncode == 0:
        ok_n += 1
    print("  -> %s rc=%s (%.1fs)" % (cp.name, r.returncode, time.time() - t0))
print("MILESTONES %d/5 %s" % (ok_n, "OK" if ok_n == 5 else "FAILED"))
sys.exit(0 if ok_n == 5 else 1)
