"""Recompute everything from scratch in a separate folder and compare with results/.

    python scripts/reproduce.py [--dir DIR] [--minutes M]     resumable; writes results/rerun_check.json

Rules, CP-SAT, tabu search and re-planning are limited by step counts, not by the clock, so they must come
out identical, plans included. HiGHS stops by the clock: what it did not prove the first time is not run again,
and of the rest only the values proven in both runs are compared.
"""
from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

import run_experiments
from common import RESULTS, ROOT, read_json, save_json

# Not compared: clock times, and the solver's own effort counter, which early items were stored without.
BY_CLOCK = ("seconds", "wall_limited", "work")


def compare(old_dir: Path, new_dir: Path) -> dict:
    out = {"stages": {}, "differences": []}
    for path in sorted((old_dir / "runs").glob("*.json")):
        stage = path.stem
        old, new = read_json(path), read_json(new_dir / "runs" / path.name, {})
        plans = [{r["label"]: r["rows"] for r in read_json(d / "schedules" / path.name, [])} for d in (old_dir, new_dir)]
        n = {"items": len(old), "identical": 0, "same_proven_value": 0, "stopped_by_clock": 0, "not_run": 0, "different": 0}
        for key, a in old.items():
            b = new.get(key)
            clock = run_experiments.by_clock(stage, key)
            if stage == "copt" and not new:
                kind = "not_run"                             # coptpy is optional
            elif clock and a.get("proven") is False:
                kind = "stopped_by_clock"
            elif b is None:
                kind = "different"
            elif not clock:
                strip = lambda r: {k: v for k, v in r.items() if k not in BY_CLOCK}
                kind = "identical" if strip(a) == strip(b) and plans[0].get(key) == plans[1].get(key) else "different"
            elif a.get("proven", True) and b.get("proven", True):
                kind = "same_proven_value" if a["value"] == b["value"] else "different"
            else:
                kind = "stopped_by_clock"
            n[kind] += 1
            if kind == "different":
                out["differences"].append(f"{stage}: {key}")
        out["stages"][stage] = n
    out["total"] = {k: sum(s[k] for s in out["stages"].values()) for k in
                    ("items", "identical", "same_proven_value", "stopped_by_clock", "not_run", "different")}
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", default=str(ROOT / "local" / "rerun"))
    ap.add_argument("--minutes", type=float, default=1e9)
    args = ap.parse_args()
    code = run_experiments.main(["--out", args.dir, "--minutes", str(args.minutes), "--like", str(RESULTS)])
    if code:
        return code
    res = compare(RESULTS, Path(args.dir))
    save_json(RESULTS / "rerun_check.json", {"date": time.strftime("%Y-%m-%d"), **res})
    print(res["total"], res["differences"][:10])
    return 1 if res["differences"] else 0


if __name__ == "__main__":
    sys.exit(main())
