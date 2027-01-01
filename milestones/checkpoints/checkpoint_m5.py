# -*- coding: utf-8 -*-
"""M5 checkpoint: trial/audit/records/rubric/patch/story artifacts packaged."""
import json, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import _lib


def main():
    pt = _lib.read("solution/reference-solution.patch")
    patch_ok = len(pt) > 8000 and "0002_audit.py" in pt and "0003_perf_indexes.py" in pt and "observability.py" in pt and "chat/views.py" in pt
    rj = json.loads(_lib.read("rubric.json")) if _lib.exists("rubric.json") else {}
    rubric_ok = len(rj.get("items", [])) >= 25 and _lib.exists("rubric.md")
    trial_ok = all(_lib.exists(f) for f in ("trial/TRIAL.md", "trial/trial.json", "trial/model-trial/README.md", "trial/model-trial/prompt.txt"))
    audit_ok = all(_lib.exists(f) for f in ("audit/ANTI_CHEAT.md", "audit/anti_cheat_checks.json"))
    rec_ok = all(_lib.exists(f) for f in ("records/timeline.json", "records/tokens.json", "records/timestamps.md", "records/tokens.md", "records/trajectory_template.json"))
    ms_ok = all(_lib.exists(f) for f in ("milestones/milestones.json", "milestones/milestones.md", "milestones/checkpoints/checkpoint_m%d.py" % 1,
                                        "milestones/checkpoints/checkpoint_m2.py", "milestones/checkpoints/checkpoint_m3.py",
                                        "milestones/checkpoints/checkpoint_m4.py", "milestones/checkpoints/checkpoint_m5.py"))
    logs_ok = all(_lib.exists("logs/" + f) for f in ("trial.log", "clean-repro.log", "legacy-tests.log", "bench.log"))
    ok = patch_ok and rubric_ok and trial_ok and audit_ok and rec_ok and ms_ok and logs_ok
    _lib.finish("M5", "trial/audit/records/packaging", ok,
                {"patch": patch_ok, "rubric": rubric_ok, "trial": trial_ok, "audit": audit_ok, "records": rec_ok, "milestones": ms_ok, "logs": logs_ok})


if __name__ == "__main__":
    main()
