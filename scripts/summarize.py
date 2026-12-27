"""Turn results/runs/*.json into results/summary.json: every number the README uses, plus the verdicts on
the failure criteria F1 to F7 of docs/design.md.

    python scripts/summarize.py
"""
from __future__ import annotations

import sys
from statistics import mean, median

from common import RESULTS, read_json, save_json
from jobshop.check import check_record
from jobshop.instance import FT, LA, MK, load, published_bounds
from run_experiments import CONFIG, SEEDS, SMALL, TEN

JOB = FT + LA
POLICIES = ["shift", "0", "1", "5", "tie"]


def r1(x):
    return round(x, 1)


def r2(x):
    return round(x, 2)


def runs(stage):
    return read_json(RESULTS / "runs" / f"{stage}.json", {})


def static(pub):
    rules, cp, highs, tabu, copt = (runs(s) for s in ("rules", "cp", "highs", "tabu", "copt"))
    every, rand = runs("rules_all"), runs("rules_random")
    table = {}
    for n in JOB + MK:
        t = [tabu[f"{n} {s}"]["value"] for s in SEEDS]
        lo, hi = pub[n]
        inst = load(n)
        table[n] = {"jobs": inst.n_jobs, "machines": inst.n_machines, "operations": inst.n_ops, "published": [lo, hi],
                    "rule": every[n]["best_rule"], "rule_value": every[n]["best"], "rules_tried": len(every[n]["values"]),
                    "rule_gap": r1(100 * (every[n]["best"] / hi - 1)),
                    "basic_rule": rules[n]["best_rule"], "basic_rule_value": rules[n]["best"], "random_value": min(rand[n]["value"], every[n]["best"]),
                    "simple_bound": rules[n]["lower_bound"],
                    "cp": cp[n]["value"], "cp_bound": cp[n]["bound"], "cp_proven": cp[n]["proven"],
                    "highs": highs[n]["value"], "highs_bound": highs[n]["bound"], "highs_proven": highs[n]["proven"],
                    "tabu_mean": r1(mean(t)), "tabu_best": min(t), "tabu_worst": max(t), "tabu_median": median(t),
                    "tabu_gap": r2(100 * (mean(t) / hi - 1))}

    def group(names):
        gap = lambda f: mean(100 * (f(table[n]) / table[n]["published"][1] - 1) for n in names)
        exact_mean = lambda n: mean(tabu[f"{n} {s}"]["value"] for s in SEEDS)
        return {
            "instances": len(names), "cp_proven": sum(table[n]["cp_proven"] for n in names),
            "cp_matches_published": sum(table[n]["cp"] == table[n]["published"][1] for n in names),
            "cp_not_proven": [n for n in names if not table[n]["cp_proven"]],
            "highs_proven": sum(table[n]["highs_proven"] for n in names),
            "highs_matches_published": sum(table[n]["highs"] == table[n]["published"][1] for n in names),
            "highs_bound_is_optimal": sum(table[n]["highs_bound"] == table[n]["published"][1] for n in names),
            "of_these_by_load_row": sum(table[n]["highs_bound"] == table[n]["published"][1] == table[n]["simple_bound"]
                                        for n in names),
            "rules_tried": max(table[n]["rules_tried"] for n in names),
            "rule_gap": r2(gap(lambda t: t["rule_value"])), "basic_rule_gap": r2(gap(lambda t: t["basic_rule_value"])),
            "random_gap": r2(gap(lambda t: t["random_value"])),
            "single_rules": {r: r1(mean(100 * (every[n]["values"][r] / table[n]["published"][1] - 1) for n in names))
                             for r in every[names[0]]["values"]},
            "rule_is_optimal": sum(table[n]["rule_value"] == table[n]["published"][1] for n in names),
            "tabu_gap": r2(mean(100 * (exact_mean(n) / table[n]["published"][1] - 1) for n in names)),
            "tabu_gap_best_seed": r2(gap(lambda t: t["tabu_best"])), "tabu_gap_worst_seed": r2(gap(lambda t: t["tabu_worst"])),
            "tabu_largest_gap": max((table[n]["tabu_gap"], n) for n in names),
            "tabu_reaches_published_in_some_seed": sum(table[n]["tabu_best"] == table[n]["published"][1] for n in names),
            "tabu_reaches_published_in_all_seeds": sum(table[n]["tabu_worst"] == table[n]["published"][1] for n in names),
            "tabu_below_rule_percent": r2(mean(100 * (1 - exact_mean(n) / table[n]["rule_value"]) for n in names)),
            "tabu_below_basic_rule_percent": r2(mean(100 * (1 - exact_mean(n) / table[n]["basic_rule_value"]) for n in names)),
            "tabu_below_random_percent": r2(mean(100 * (1 - exact_mean(n) / table[n]["random_value"]) for n in names)),
            "not_better_than_rule": [n for n in names if table[n]["tabu_median"] >= table[n]["rule_value"]],
        }

    conflicts = []
    for n in JOB + MK:
        lo, hi = pub[n]
        proven = [r[n]["value"] for r in (cp, highs) if r[n]["proven"]] + [copt[n]["value"] for _ in [0] if n in copt]
        if len(set(proven)) > 1 or any(not lo <= v <= hi for v in proven):
            conflicts.append(n)
        for r in (cp, highs):
            if r[n]["value"] is not None and r[n]["value"] < lo or r[n]["bound"] is not None and r[n]["bound"] > hi:
                conflicts.append(n)
    both = [n for n in JOB + MK if table[n]["cp_proven"] and table[n]["highs_proven"]]
    return {"table": table, "job_shop": group(JOB), "flexible": group(MK), "conflicts": sorted(set(conflicts)),
            "proven_by_both": len(both), "copt_checked": len(copt),
            "copt_same": sum(v["same_value_as_highs"] for v in copt.values())}


def controls(pub):
    tabu, anyswap, big = runs("tabu"), runs("any_swap"), runs("big_m")
    rows = {n: {"critical_only": r1(mean(tabu[f"{n} {s}"]["value"] for s in SEEDS)),
                **{f"any_pair_{how}": r1(mean(anyswap[f"{n} {s} {how}"]["value"] for s in SEEDS)) for how in ("estimate", "exact")},
                "published": pub[n][1]} for n in TEN}
    gap = lambda key: r2(mean(100 * (rows[n][key] / rows[n]["published"] - 1) for n in TEN))
    variants = ["tight", "loose", "tight, no load rows", "tight, no presolve", "loose, no presolve"]
    out = {"instances": len(TEN), "critical_only_gap": gap("critical_only"), "any_pair_gap": gap("any_pair_estimate"),
           "any_pair_exact_gap": gap("any_pair_exact"), "table": rows}
    bm = {v: {"proven": sum(big[f"{n} {v}"]["proven"] for n in SMALL), "of": len(SMALL),
              "nodes": {n: big[f"{n} {v}"]["nodes"] for n in SMALL},
              "proven_each": {n: big[f"{n} {v}"]["proven"] for n in SMALL},
              "bound": {n: big[f"{n} {v}"]["bound"] for n in SMALL},
              "bound_gap": r1(mean(100 * (1 - big[f"{n} {v}"]["bound"] / pub[n][0]) for n in SMALL))} for v in variants}
    both = lambda vs: [n for n in SMALL if all(big[f"{n} {v}"]["proven"] for v in vs)]
    for pair in (variants[:2], variants[3:]):
        for v in pair:
            bm[v]["nodes_on_common"] = sum(big[f"{n} {v}"]["nodes"] for n in both(pair))
            bm[v]["common"] = both(pair)
    return {"critical_path": out, "big_m": {"seconds": CONFIG["big_m_seconds"], "variants": bm}}


def replan():
    data, simple = runs("replan"), runs("replan_simple")
    out = {}
    names = CONFIG["replan_instances"]
    groups = {"job_shop": [n for n in names if n not in MK], "flexible": [n for n in names if n in MK], "all": names}
    for g, members in groups.items():
        for kind in ("stop", "rush"):
            cases = [f"{n} {kind} {i}" for n in members for i in range(CONFIG["replan_events_per_kind"])]
            block = {"cases": len(cases)}
            for p in POLICIES + ["simple"]:
                rows = [simple[c] if p == "simple" else data[f"{c} {p}"] for c in cases]
                ref = [data[f"{c} shift"] for c in cases]
                block[p] = {
                    "delay_percent": r2(mean(100 * (r["makespan"] / r["base_makespan"] - 1) for r in rows)),
                    "makespan_vs_shift_percent": r2(mean(100 * (1 - r["makespan"] / q["makespan"]) for r, q in zip(rows, ref))),
                    "makespan_vs_simple_percent": r2(mean(100 * (1 - r["makespan"] / simple[c]["makespan"])
                                                          for r, c in zip(rows, cases))),
                    "changed": r1(mean(r["changed"] for r in rows)),
                    "changed_percent": r1(mean(100 * r["changed"] / r["open_operations"] for r in rows)),
                    "machine_changed": r1(mean(r["machine_changed"] for r in rows)),
                    "order_changed": r1(mean(r["order_changed"] for r in rows)),
                    "order_changed_percent": r1(mean(100 * r["order_changed"] / r["open_operations"] for r in rows)),
                    "rush_late_percent": r2(mean(100 * r["rush_late"] / r["base_makespan"] for r in rows)),
                    "rush_on_time": sum(r["rush_late"] == 0 for r in rows),
                    "shorter_than_shift": sum(r["makespan"] < q["makespan"] for r, q in zip(rows, ref)),
                    "longer_than_shift": sum(r["makespan"] > q["makespan"] for r, q in zip(rows, ref)),
                    "proven": sum(r.get("proven", True) for r in rows)}
            block["open_operations"] = r1(mean(data[f"{c} shift"]["open_operations"] for c in cases))
            out[f"{g} {kind}"] = block
    every = [k[:-6] for k in data if k.endswith(" shift")]
    pick = lambda p, f: [(simple[c] if p == "simple" else data[f"{c} {p}"])[f] for c in every]
    vs = lambda p, q: [100 * (a / b - 1) for a, b in zip(pick(p, "makespan"), pick(q, "makespan"))]
    fewer = lambda p, q: r1(100 * (1 - sum(pick(p, "changed")) / sum(pick(q, "changed"))))
    versus = lambda p, q: {"percent": r2(mean(vs(p, q))), "largest_percent": r2(max(vs(p, q))), "earlier": sum(x < 0 for x in vs(p, q)),
                           "same": sum(x == 0 for x in vs(p, q)), "later": sum(x > 0 for x in vs(p, q))}
    unproven = {p: [c for c in every if not data[f"{c} {p}"].get("proven", True)] for p in POLICIES}
    out["overall"] = {
        "cases": len(every), "free_vs_shift": versus("0", "shift"), "free_vs_simple": versus("0", "simple"),
        "price1_vs_free": versus("1", "0"), "price5_vs_free": versus("5", "0"), "tie_vs_free": versus("tie", "0"),
        "changed": {p: r1(mean(pick(p, "changed"))) for p in POLICIES + ["simple"]},
        "fewer_changes_than_free": {p: fewer(p, "0") for p in ("1", "5", "tie")},
        "fewer_changes_than_shift": {p: fewer(p, "shift") for p in ("1", "5", "tie")},
        "tie_changes_versus_shift": {"fewer": sum(a < b for a, b in zip(pick("tie", "changed"), pick("shift", "changed"))),
                                     "same": sum(a == b for a, b in zip(pick("tie", "changed"), pick("shift", "changed"))),
                                     "more": sum(a > b for a, b in zip(pick("tie", "changed"), pick("shift", "changed")))},
        "solved": sum(len(every) for p in POLICIES if p != "shift"), "unproven": {p: len(v) for p, v in unproven.items()},
        "unproven_total": sum(len(v) for v in unproven.values()),
        "simple_plans_tried": {k: max(len(simple[c]["values"]) for c in every if f" {k} " in c) for k in ("stop", "rush")}}
    return out


def tardiness(pub):
    data, every = runs("tardiness"), runs("tardiness_rules")
    rows, conflicts = {}, []
    for f in CONFIG["tightness"]:
        for n in TEN:
            t = [data[f"{n} {f} tabu {s}"]["value"] for s in SEEDS]
            cp, rule = data[f"{n} {f} cp"], data[f"{n} {f} rules"]
            rows[f"{n} {f}"] = {"published": pub[f][n], "rule": every[f"{n} {f}"]["best_rule"], "rule_value": every[f"{n} {f}"]["best"],
                                "basic_rule": rule["best_rule"], "basic_rule_value": rule["best"],
                                "tabu_mean": r1(mean(t)), "tabu_best": min(t), "tabu_worst": max(t),
                                "cp": cp["value"], "cp_bound": cp["bound"], "cp_proven": cp["proven"]}
            if cp["proven"] and cp["value"] != pub[f][n] or cp["bound"] > pub[f][n]:
                conflicts.append(f"{n} {f}")
    small = {n: {"cp": data[f"{n} 1.3 cp"]["value"], "highs": data[f"{n} 1.3 highs"]["value"],
                 "both_proven": data[f"{n} 1.3 cp"]["proven"] and data[f"{n} 1.3 highs"]["proven"]} for n in SMALL}
    conflicts += [n for n, r in small.items() if r["both_proven"] and r["cp"] != r["highs"]]
    tot = lambda key, sel=rows: r1(sum(sel[k][key] for k in sel))
    out = {"cases": len(rows), "rules_tried": max(len(v["values"]) for v in every.values()), "table": rows, "small": small, "small_both_proven": sum(r["both_proven"] for r in small.values()),
           "conflicts": conflicts, "cp_proven": sum(r["cp_proven"] for r in rows.values()),
           "cp_matches_published": sum(r["cp"] == r["published"] for r in rows.values()),
           "tabu_matches_published": sum(r["tabu_best"] == r["published"] for r in rows.values())}
    for f in CONFIG["tightness"] + ["all"]:
        sel = {k: r for k, r in rows.items() if f == "all" or k.endswith(f)}
        s = {key: tot(key, sel) for key in ("published", "rule_value", "basic_rule_value", "tabu_mean", "tabu_best", "cp")}
        s["tabu_below_rule_percent"] = r1(100 * (1 - s["tabu_mean"] / s["rule_value"]))
        s["tabu_below_basic_rule_percent"] = r1(100 * (1 - s["tabu_mean"] / s["basic_rule_value"]))
        s["tabu_above_published_percent"] = r1(100 * (s["tabu_mean"] / s["published"] - 1))
        s["cp_above_published_percent"] = r1(100 * (s["cp"] / s["published"] - 1))
        out[f"sum {f}"] = s
    return out


def main() -> int:
    pub = published_bounds()
    s = {"static": static(pub["makespan"]), "controls": controls(pub["makespan"]), "replan": replan(),
         "tardiness": tardiness(pub["weighted_tardiness"])}
    total = failed = 0
    for path in sorted((RESULTS / "schedules").glob("*.json")):
        for rec in read_json(path):
            total += 1
            failed += bool(check_record(rec))
    s["checked"] = {"schedules": total, "with_violations": failed}
    j, m, cr, o, t = s["static"]["job_shop"], s["static"]["flexible"], s["controls"]["critical_path"], s["replan"]["overall"], s["tardiness"]
    not_better = [n for n in j["not_better_than_rule"] + m["not_better_than_rule"]
                  if s["static"]["table"][n]["rule_value"] != s["static"]["table"][n]["published"][1]]
    s["failed_criteria"] = {
        "F1": failed > 0, "F2": bool(s["static"]["conflicts"] or t["conflicts"]),
        "F3": j["tabu_gap"] > 3 or m["tabu_gap"] > 5 or bool(not_better),
        "F4": min(cr["any_pair_gap"], cr["any_pair_exact_gap"]) <= cr["critical_only_gap"],
        "F5": o["free_vs_shift"]["percent"] > -1,
        "F6": o["fewer_changes_than_free"]["1"] < 20 or o["price1_vs_free"]["percent"] > 1,
        "F6 price 5": o["fewer_changes_than_free"]["5"] < 20 or o["price5_vs_free"]["percent"] > 1,
        "F7": t["sum all"]["tabu_below_rule_percent"] < 10}
    save_json(RESULTS / "summary.json", s)
    print("schedules", s["checked"], "failed criteria", s["failed_criteria"])
    return 0


if __name__ == "__main__":
    sys.exit(main())
