"""Run the planned experiments (docs/design.md). Every finished item is saved at once, so the script can
be stopped and started again.

    python scripts/run_experiments.py                         everything that is missing in results/
    python scripts/run_experiments.py rules cp                only these stages
    python scripts/run_experiments.py --out DIR --minutes 9   other folder, stop starting new items after 9 minutes
"""
from __future__ import annotations

import argparse
import os
import platform
import sys
import time
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path

os.environ.setdefault("OMP_NUM_THREADS", "2")

from common import RESULTS, ROOT, read_json, save_json
from jobshop.check import check_record
from jobshop.cp import solve_cp
from jobshop.instance import FT, LA, MK, Schedule, load
from jobshop.mip import solve_copt, solve_highs
from jobshop.reschedule import Event, draw_events, left_shift, measure, record, replan, shift_only
from jobshop.rules import MAKESPAN_RULES, TARDINESS_RULES, dispatch
from jobshop.tabu import simple_lower_bound, tabu_flexible, tabu_jobshop, tabu_tardiness
from jobshop.tardiness import due_dates, job_weights, weighted_tardiness

ALL = FT + LA + MK
TEN = ["ft10", "la16", "la17", "la18", "la19", "la20"]            # 10 jobs, 10 machines
SMALL = ["ft06", "la01", "la02", "la03", "la04", "la05"]
SEEDS = [0, 1, 2, 3, 4]
CONFIG = {
    "highs_seconds": 120, "copt_seconds": 600, "cp_work": 40.0, "cp_work_flexible": 15.0, "threads": 2, "seeds": SEEDS,
    "tabu_iterations": {"job shop": 40000, "flexible": 3000, "tardiness": 10000},
    "big_m_seconds": 60, "replan_instances": TEN + MK[:5], "replan_events_per_kind": 2,
    "replan_prices": [0, 1, 5, "tie"], "replan_work": 10.0, "tightness": ["1.3", "1.5"],
}
# Page: the instances have no time unit, so the page assumes one (minutes per unit) to talk about hours.
PAGE = {"ft06": 10, "la01": 1, "la16": 1, "mk01": 15}
PAGE_HOURS = [1, 2, 4]


class Store:
    """results/runs/<stage>.json holds the numbers, results/schedules/<stage>.json the plans."""

    def __init__(self, out: Path, stage: str):
        self.runs_path = out / "runs" / f"{stage}.json"
        self.plans_path = out / "schedules" / f"{stage}.json"
        self.runs = read_json(self.runs_path, {})
        self.plans = {r["label"]: r for r in read_json(self.plans_path, [])}

    def has(self, key):
        return key in self.runs

    def add(self, key, run, plans=()):
        for rec in plans:
            bad = check_record(rec)
            if bad:
                raise RuntimeError(f"infeasible plan for {key}: {bad[:3]}")
            self.plans[rec["label"]] = rec
        self.runs[key] = run
        if plans:
            save_json_compact(self.plans_path, list(self.plans.values()))
        save_json(self.runs_path, self.runs)
        print(time.strftime("%H:%M:%S"), self.runs_path.stem, key, {k: v for k, v in run.items() if k != "values"},
              flush=True)


def save_json_compact(path, records):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    from common import dumps
    tmp.write_text(dumps(records, depth=1) + "\n", encoding="utf-8", newline="\n")
    os.replace(tmp, path)


def plan_of(rec) -> Schedule:
    rows = rec["rows"]
    return Schedule([r[3] for r in rows], [r[2] for r in rows], [r[4] - r[3] for r in rows])


def simple_record(inst, sched, label, due=None, weight=None):
    rec = {"instance": inst.name, "label": label, "claimed": {"makespan": sched.makespan}, "rows": sched.rows(inst)}
    if due is not None:
        rec.update(due=due, weight=weight)
        rec["claimed"]["weighted_tardiness"] = weighted_tardiness(inst, sched, due, weight)
    return rec


def tuned():
    t = read_json(RESULTS / "tuning.json", {})
    if "flexible" not in t:
        return None                                  # tuning is not finished; the tabu stages cannot start yet
    keys = {"job shop": ("neighbourhood", "tenure", "stall"), "flexible": ("tenure", "stall")}
    return {k: {f: t[k]["chosen"][f] for f in fs} for k, fs in keys.items()}


# ---- stages: each yields (key, function that returns (run, plans)) ---------------------------------

def stage_rules(_):
    for name in ALL:
        def job(name=name):
            inst = load(name)
            plans = {r: dispatch(inst, r) for r in MAKESPAN_RULES}
            values = {r: s.makespan for r, s in plans.items()}
            best = min(values, key=values.get)
            return ({"values": values, "best_rule": best, "best": values[best], "lower_bound": simple_lower_bound(inst)},
                    [simple_record(inst, plans[best], name)])
        yield name, job


def _exact_run(inst, r, label, **kw):
    sched = r.pop("schedule", None)
    return r, ([simple_record(inst, sched, label, **kw)] if sched else [])


def stage_cp(_):
    for name in ALL:
        work = CONFIG["cp_work_flexible" if load(name).flexible else "cp_work"]
        yield name, lambda name=name, work=work: _exact_run(load(name), solve_cp(load(name), work_limit=work), name)


def stage_highs(_):
    for name in ALL:
        yield name, lambda name=name: _exact_run(
            load(name), solve_highs(load(name), time_limit=CONFIG["highs_seconds"], threads=CONFIG["threads"]), name)


def stage_copt(out):
    """Only on instances HiGHS has proven; only equality of the value is recorded (see docs/design.md)."""
    done = read_json(out / "runs" / "highs.json", {})
    for name in ALL:
        r = done.get(name)
        if r and r["proven"] and max(r["rows"], r["columns"]) <= 2000:
            def job(name=name, want=r["value"]):
                c = solve_copt(load(name), time_limit=CONFIG["copt_seconds"], threads=CONFIG["threads"])
                if not c["proven"]:
                    return None, []
                return {"same_value_as_highs": c["value"] == want, "value": c["value"]}, []
            yield name, job


def stage_tabu(_):
    cfg = tuned()
    for name in ALL:
        for seed in SEEDS:
            def job(name=name, seed=seed):
                inst = load(name)
                kind = "flexible" if inst.flexible else "job shop"
                fn = tabu_flexible if inst.flexible else tabu_jobshop
                t0 = time.perf_counter()
                r = fn(inst, seed=seed, iterations=CONFIG["tabu_iterations"][kind], target=simple_lower_bound(inst),
                       **cfg[kind])
                r["seconds"] = round(time.perf_counter() - t0, 1)
                sched = r.pop("schedule")
                return r, [simple_record(inst, sched, f"{name} {seed}")]
            yield f"{name} {seed}", job


def stage_any_swap(_):
    cfg = tuned()["job shop"]
    for name in TEN:
        for seed in SEEDS:
            def job(name=name, seed=seed):
                r = tabu_jobshop(load(name), seed=seed, iterations=CONFIG["tabu_iterations"]["job shop"],
                                 any_swap=True, **cfg)
                sched = r.pop("schedule")
                return r, [simple_record(load(name), sched, f"{name} {seed}")]
            yield f"{name} {seed}", job


def stage_big_m(_):
    variants = {"tight": {}, "loose": {"tight": False}, "tight, no load rows": {"load_rows": False},
                "tight, no presolve": {"presolve": False}, "loose, no presolve": {"tight": False, "presolve": False}}
    for name in SMALL:
        for label, kw in variants.items():
            yield f"{name} {label}", lambda name=name, kw=kw, label=label: _exact_run(
                load(name), solve_highs(load(name), time_limit=CONFIG["big_m_seconds"], threads=CONFIG["threads"], **kw),
                f"{name} {label}")


def stage_tardiness(_):
    def terms(name, f):
        inst = load(name)
        return inst, due_dates(inst, f), job_weights(inst.n_jobs)

    def rules(name, f):
        inst, due, w = terms(name, f)
        plans = {r: dispatch(inst, r, due, w) for r in MAKESPAN_RULES + TARDINESS_RULES}
        values = {r: weighted_tardiness(inst, s, due, w) for r, s in plans.items()}
        best = min(values, key=values.get)
        return inst, due, w, plans[best], values, best

    cases = [(n, f) for n in TEN for f in CONFIG["tightness"]] + [(n, "1.3") for n in SMALL]
    for name, f in cases:
        def job_rules(name=name, f=f):
            inst, due, w, plan, values, best = rules(name, f)
            return ({"values": values, "best_rule": best, "best": values[best]},
                    [simple_record(inst, plan, f"{name} {f} rules", due, w)])

        def job_cp(name=name, f=f):
            inst, due, w, _, values, best = rules(name, f)
            r = solve_cp(inst, due=due, weight=w, known_value=values[best], work_limit=CONFIG["cp_work"])
            return _exact_run(inst, r, f"{name} {f} cp", due=due, weight=w)

        def job_highs(name=name, f=f):
            inst, due, w, plan, _, _ = rules(name, f)
            r = solve_highs(inst, due=due, weight=w, known=plan, time_limit=CONFIG["highs_seconds"],
                            threads=CONFIG["threads"])
            return _exact_run(inst, r, f"{name} {f} highs", due=due, weight=w)

        yield f"{name} {f} rules", job_rules
        yield f"{name} {f} cp", job_cp
        if name in SMALL:
            yield f"{name} {f} highs", job_highs
            continue
        for seed in SEEDS:
            def job_tabu(name=name, f=f, seed=seed):
                inst, due, w, plan, _, _ = rules(name, f)
                cfg = tuned()["job shop"]
                t0 = time.perf_counter()
                r = tabu_tardiness(inst, due, w, plan, seed=seed, iterations=CONFIG["tabu_iterations"]["tardiness"],
                                   tenure=cfg["tenure"], stall=cfg["stall"])
                r["seconds"] = round(time.perf_counter() - t0, 1)
                sched = r.pop("schedule")
                return r, [simple_record(inst, sched, f"{name} {f} tabu {seed}", due, w)]
            yield f"{name} {f} tabu {seed}", job_tabu


def base_plan(out, name):
    recs = {r["label"]: r for r in read_json(out / "schedules" / "cp.json", [])}
    return left_shift(load(name), plan_of(recs[name]))


def _replan_job(name, base, event, price, label, work):
    inst = load(name)
    if price is None:
        new, info = shift_only(inst, base, event), {}
    else:
        r = replan(inst, base, event, price, work_limit=work)
        new, info = r["schedule"], {k: r[k] for k in ("value", "bound", "proven", "seconds", "work", "wall_limited")}
    return ({**measure(inst, base, new, event), "base_makespan": base.makespan, "event": record_event(event), **info},
            [record(inst, base, event, new, label)])


def record_event(e: Event):
    return {"stop": f"machine {e.machine} stops from {e.now} to {e.now + e.length}",
            "rush": f"job {e.rush_job} ordered again at {e.now}"}[e.kind]


def stage_replan(out):
    for name in CONFIG["replan_instances"]:
        base = base_plan(out, name)
        for i, event in enumerate(draw_events(load(name), base, CONFIG["replan_events_per_kind"])):
            for price in [None] + CONFIG["replan_prices"]:
                label = f"{name} {event.kind} {i % CONFIG['replan_events_per_kind']} {'shift' if price is None else price}"
                yield label, lambda a=(name, base, event, price, label, CONFIG["replan_work"]): _replan_job(*a)


def stage_page(out):
    """The stops and rush orders one can click on the page; the event is always at 30 % of the plan."""
    for name, minutes in PAGE.items():
        inst = load(name)
        base = base_plan(out, name)
        now = base.makespan * 3 // 10
        events = [(f"stop {m} {h}", Event("stop", now, m, h * 60 // minutes))
                  for m in range(inst.n_machines) for h in PAGE_HOURS]
        events += [(f"rush {j}", Event("rush", now, rush_job=j)) for j in range(inst.n_jobs)]
        for tag, event in events:
            for price in (None, 0, 1):
                label = f"{name} {tag} {'shift' if price is None else price}"
                yield label, lambda a=(name, base, event, price, label, 5.0): _replan_job(*a)


STAGES = {"rules": stage_rules, "cp": stage_cp, "tabu": stage_tabu, "highs": stage_highs, "copt": stage_copt,
          "big_m": stage_big_m, "any_swap": stage_any_swap, "tardiness": stage_tardiness, "replan": stage_replan,
          "page": stage_page}


def environment():
    def ver(p):
        try:
            return version(p)
        except PackageNotFoundError:
            return None
    system = f"{platform.system()} {platform.release()}"
    if platform.system() == "Windows" and int(platform.version().split(".")[-1]) >= 22000:
        system = "Windows 11"                        # some Python versions still report 10
    return {"processor": "Intel Core i7-11370H，4 核 8 线程，16 GB，同时有别的任务在跑", "system": system, "python": platform.python_version(),
            "highspy": ver("highspy"), "ortools": ver("ortools"), "coptpy": ver("coptpy")}


def by_clock(stage, key):
    """HiGHS and COPT stop after a number of seconds, everything else after a number of steps."""
    return stage in ("highs", "copt", "big_m") or key.endswith(" highs")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("stages", nargs="*")
    ap.add_argument("--out", default=str(RESULTS))
    ap.add_argument("--minutes", type=float, default=1e9)
    ap.add_argument("--like", help="folder of an earlier run: skip what the clock stopped there without a proof")
    ap.add_argument("--keys", default="", help="only items whose name contains this text")
    args = ap.parse_args(argv)
    out, stop = Path(args.out).resolve(), time.time() + 60 * args.minutes
    save_json(out / "config.json", {"settings": CONFIG, "page_minutes_per_unit": PAGE, "tabu_choice": tuned(),
                                    "environment": environment()})
    for stage in args.stages or list(STAGES):
        if stage == "copt" and environment()["coptpy"] is None:
            print("coptpy is not installed, the COPT cross-check is skipped")
            continue
        store = Store(out, stage)
        earlier = read_json(Path(args.like) / "runs" / f"{stage}.json", {}) if args.like else {}
        for key, job in STAGES[stage](out):
            if args.keys not in key or store.has(key) or by_clock(stage, key) and earlier.get(key, {}).get("proven") is False:
                continue
            if time.time() > stop:
                print("time is up, run again to continue")
                return 3
            run, plans = job()
            if run is not None:
                store.add(key, run, plans)
        print(f"stage {stage} complete: {len(store.runs)} items", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
