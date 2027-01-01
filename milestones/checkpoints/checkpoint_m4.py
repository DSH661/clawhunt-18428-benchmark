# -*- coding: utf-8 -*-
"""M4 checkpoint: independent verifier reports (56/56, 32/56), discrimination (9 variants) and mutation (12/12)."""
import json, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import _lib


def load(rel):
    try:
        return json.loads((_lib.PKG / rel).read_text(encoding="utf-8"))
    except Exception:
        return None


def main():
    rep = load("verifier/report.json")
    st = load("verifier/starter-report.json")
    dr = load("verifier/discrimination-report.json")
    mr = load("verifier/mutation-report.json")
    ref_ok = bool(rep) and rep.get("summary", {}).get("passed") == 56 and rep.get("summary", {}).get("failed") == 0
    starter_ok = bool(st) and st.get("summary", {}).get("passed") == 32 and st.get("summary", {}).get("failed") == 24
    disc_ok = bool(dr) and dr.get("ok") is True and len(dr.get("variants", [])) == 9 and all(v.get("ok") for v in dr.get("variants", []))
    mut_ok = bool(mr) and mr.get("total") == 12 and mr.get("killed") == 12 and mr.get("alive") == 0
    _lib.finish("M4", "verifier/discrimination/mutation reports", ref_ok and starter_ok and disc_ok and mut_ok,
                {"reference_56": ref_ok, "starter_32": starter_ok, "discrimination_9": disc_ok, "mutation_12": mut_ok})


if __name__ == "__main__":
    main()
