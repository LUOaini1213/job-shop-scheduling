"""Choose the tabu search settings on instances that are never reported (orb01-orb10, mk11-mk15).

    python scripts/tune_tabu.py [--minutes M]      resumable; writes results/tuning.json
"""
from __future__ import annotations

import argparse
import itertools
import json
import time

from common import RESULTS, save_json
from jobshop.instance import ORB, load, published_bounds
from jobshop.tabu import tabu_flexible, tabu_jobshop

JOB_GRID = [dict(neighbourhood=a, tenure=b, stall=c) for a, b, c in
            itertools.product(["N5", "N7"], [8, 12, 20], [1000, 4000])]
# The best point of the first grid (N7, 8, 1000) lay on its edge, so shorter values were added.
JOB_GRID += [dict(neighbourhood="N7", tenure=b, stall=c) for b, c in [(4, 500), (4, 1000), (6, 500), (6, 1000), (8, 500)]]
FLEX_GRID = [dict(tenure=b, stall=c) for b, c in itertools.product([6, 12, 20], [200, 600])]
FLEX_GRID += [dict(tenure=b, stall=c) for b, c in [(20, 100), (30, 100), (30, 200), (45, 200),   # same reason, twice
                                                          (45, 100), (70, 100), (70, 200), (100, 200)]]
PLAN = [("job shop", ORB, JOB_GRID, (100, 101), 15000), ("flexible", [f"mk{i}" for i in range(11, 16)], FLEX_GRID, (100,), 1000)]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--minutes", type=float, default=60)
    stop = time.time() + 60 * ap.parse_args().minutes
    path = RESULTS / "tuning.json"
    data = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {"runs": {}}
    known = published_bounds()["tuning_only"]
    for kind, names, grid, seeds, iterations in PLAN:
        for name, cfg, seed in itertools.product(names, grid, seeds):
            key = f"{name} {' '.join(str(v) for v in cfg.values())} {seed}"
            if key in data["runs"]:
                continue
            if time.time() > stop:
                print("time is up, run again to continue")
                return
            fn = tabu_jobshop if kind == "job shop" else tabu_flexible
            data["runs"][key] = fn(load(name), seed=seed, iterations=iterations, **cfg)["value"]
            save_json(path, data)
        rows = []
        for cfg in grid:
            tag = " ".join(str(v) for v in cfg.values())
            gaps = [100 * (data["runs"][f"{n} {tag} {s}"] / known[n][1] - 1) for n in names for s in seeds]
            rows.append({**cfg, "mean_gap_percent": round(sum(gaps) / len(gaps), 3)})
        data[kind] = {"iterations": iterations, "grid": rows, "chosen": min(rows, key=lambda r: r["mean_gap_percent"])}
        save_json(path, data)
        print(kind, data[kind]["chosen"], flush=True)


if __name__ == "__main__":
    main()
