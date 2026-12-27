"""Write docs/index.html from the stored results. The page is one file and needs no network.

    python scripts/build_page.py [--check]
"""
from __future__ import annotations

import json
import sys

from common import RESULTS, ROOT, read_json
from jobshop.graph import binding_chain
from jobshop.instance import load, published_bounds
from jobshop.reschedule import Event, extended, left_shift, rush_due
from run_experiments import ALL, PAGE, PAGE_HOURS, plan_of

PAGE_FILE = ROOT / "docs" / "index.html"


def pack(inst, sched, stop=None):
    path, _ = binding_chain(inst, sched, stop)
    return {"v": sched.makespan, "s": sched.start, "m": sched.machine, "d": sched.dur, "c": path}


def plans(stage):
    return {r["label"]: r for r in read_json(RESULTS / "schedules" / f"{stage}.json")}


def payload():
    cp, rules, cp_runs = plans("cp"), plans("rules_all"), read_json(RESULTS / "runs" / "cp.json")
    best_runs, bounds = read_json(RESULTS / "runs" / "rules_all.json"), published_bounds()["makespan"]
    out = {"hours": PAGE_HOURS, "instances": {}, "scenarios": {}}
    for name in ALL:
        inst = load(name)
        out["instances"][name] = {
            "jobs": inst.n_jobs, "machines": inst.n_machines, "flexible": inst.flexible, "published": bounds[name],
            "ops": [[inst.job_of[o], inst.pos_of[o]] for o in range(inst.n_ops)], "rule": best_runs[name]["best_rule"],
            "tried": len(best_runs[name]["values"]),
            "proven": cp_runs[name]["proven"],
            "spare": inst.n_machines - len({m for alts in inst.ops for m, _ in alts}),
            "plans": {"exact": pack(inst, left_shift(inst, plan_of(cp[name]))), "rule": pack(inst, plan_of(rules[name]))}}
    page, runs = plans("page"), read_json(RESULTS / "runs" / "page.json")
    for name, minutes in PAGE.items():
        inst = load(name)
        base = left_shift(inst, plan_of(cp[name]))
        events, now = {}, None
        for label, rec in page.items():
            if not label.startswith(name + " "):
                continue
            tag, policy = label[len(name) + 1:].rsplit(" ", 1)
            event, now = Event(**rec["event"]), rec["now"]
            stop = tuple(rec["down"]) if "down" in rec else None
            m = runs[label]
            entry = events.setdefault(tag, {"open": m["open_operations"]})
            if stop:
                entry["stop"] = stop
            else:
                entry["due"] = rush_due(extended(inst, event), event)
            entry[{"shift": "shift", "0": "free", "1": "less", "tie": "tie"}[policy]] = {
                **pack(extended(inst, event), plan_of(rec), stop), "n": [m["changed"], m["order_changed"], m["rush_late"]]}
        out["scenarios"][name] = {"minutes": minutes, "now": now, "base": pack(inst, base), "events": events}
    return out


def render():
    text = (ROOT / "scripts" / "page_template.html").read_text(encoding="utf-8")
    data = json.dumps(payload(), separators=(",", ":"), ensure_ascii=False).replace("</", "<\\/")
    return text.replace("/*DATA*/", data)


if __name__ == "__main__":
    html = render()
    if "--check" in sys.argv:
        same = PAGE_FILE.read_text(encoding="utf-8") == html
        print("page is up to date" if same else "page differs from the results, run scripts/build_page.py")
        sys.exit(0 if same else 1)
    PAGE_FILE.write_text(html, encoding="utf-8", newline="\n")
    (PAGE_FILE.parent / ".nojekyll").write_text("", encoding="utf-8")
    print(f"wrote {PAGE_FILE.name}, {len(html) // 1024} KB")
