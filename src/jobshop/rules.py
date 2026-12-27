"""Dispatching rules: build a plan step by step, each time picking the next operation by one simple number.

Three ways of building the plan:
  direct   look at the operations that can start earliest and pick one of them; it goes to the machine that
           finishes it first. In the classic job shop a machine then never stands idle while work for it
           is waiting. In the flexible job shop this is not so: the machine that finishes the operation
           first need not be the one that is free now, and the free one may stay idle.
  queue    only different for the flexible job shop: the machine that is free first picks from the
           operations it can do itself. Here no machine stands idle while it could start something.
  active   find the operation that could finish earliest, say at time c on machine m, and pick among
           everything that could start on m before c. A machine may wait a little for a more urgent
           operation, but never so long that another one would have fitted in completely.
"""
from __future__ import annotations

import math
import random

from .instance import Instance, Schedule

MAKESPAN_RULES = ["SPT", "LPT", "MWKR", "LWKR", "FIFO"]          # the start plans of all searches come from these
MORE_RULES = ["MOPNR", "LOPNR", "LRM", "SRM", "SPT/TWKR", "LPT/TWKR", "SPT/TWK", "LPT/TWK", "WINQ"]
TARDINESS_RULES = ["EDD", "WSPT", "ATC"]
MORE_TARDINESS_RULES = ["MDD", "S/OPN", "ATC 1", "ATC 3"]
BUILDS = ["direct", "queue", "active"]


def dispatch(inst: Instance, rule: str, due=None, weight=None, *, build="direct", past=None, now=0, down=None,
             plan=None, first=None, noise=0.0, rng=None) -> Schedule:
    """Plan `inst` with one rule.

    past, now, down   a plan already under way: past[o] = (machine, start, length) is history, nothing else
                      starts before `now`, and machine down[0] is stopped until down[2]
    plan              {operation: planned start}, used by the rule PLAN (keep to the old order)
    first             job that goes before all others (a rush order)
    noise, rng        multiply every priority by a random factor between 1 - noise and 1 + noise
    """
    n = inst.n_ops
    start, machine, dur = [0] * n, [0] * n, [0] * n
    free = [now] * inst.n_machines
    ready = [now] * inst.n_jobs
    step = [0] * inst.n_jobs
    shortest = [min(t for _, t in alts) for alts in inst.ops]
    remaining = [sum(shortest[inst.offset[j] + k] for k in range(len(job))) for j, job in enumerate(inst.jobs)]
    total = remaining[:]
    mean_p = sum(shortest) / n
    for o, (m, s, d) in (past or {}).items():
        j = inst.job_of[o]
        start[o], machine[o], dur[o] = s, m, d
        free[m], ready[j] = max(free[m], s + d), max(ready[j], s + d)
        remaining[j] -= shortest[o]
        step[j] += 1
    if down:
        free[down[0]] = max(free[down[0]], down[2])

    def queue_ahead(o, j, t):
        """Work standing before the machine of the job's next operation (the shortest such queue)."""
        if step[j] + 1 == len(inst.jobs[j]):
            return 0
        waiting = [0] * inst.n_machines
        for i, job in enumerate(inst.jobs):
            if i != j and step[i] < len(job) and ready[i] <= t:
                for m, p in job[step[i]]:
                    waiting[m] += p / len(job[step[i]])
        return min(max(0, free[m] - t) + waiting[m] for m, _ in inst.ops[o + 1])

    def priority(o, j, t, p):
        left = len(inst.jobs[j]) - step[j]
        if rule == "SPT":                    # shortest processing time first
            return p
        if rule == "LPT":                    # longest processing time first
            return -p
        if rule == "MWKR":                   # most work remaining in the job first
            return -remaining[j]
        if rule == "LWKR":                   # least work remaining in the job first
            return remaining[j]
        if rule == "FIFO":                   # has waited longest
            return ready[j]
        if rule == "MOPNR":                  # most operations remaining, ties by work remaining
            return -left - 1e-6 * remaining[j]
        if rule == "LOPNR":                  # fewest operations remaining
            return left + 1e-6 * remaining[j]
        if rule == "LRM":                    # most work remaining after this operation
            return p - remaining[j]
        if rule == "SRM":                    # least work remaining after this operation
            return remaining[j] - p
        if rule == "SPT/TWKR":               # short operation of a job with much work left
            return p / remaining[j]
        if rule == "LPT/TWKR":
            return -p / remaining[j]
        if rule == "SPT/TWK":                # short operation of a job with much work in total
            return p / total[j]
        if rule == "LPT/TWK":
            return -p / total[j]
        if rule == "WINQ":                   # least work queuing at the job's next machine
            return queue_ahead(o, j, t)
        if rule == "PLAN":                   # order of the old plan, work without a planned start first
            return plan.get(o, -1)
        if rule == "EDD":                    # earliest due date first
            return due[j]
        if rule == "MDD":                    # due date, or the earliest possible finish if that is later
            return max(due[j], t + remaining[j])
        if rule == "S/OPN":                  # least slack per remaining operation
            return (due[j] - t - remaining[j]) / left
        if rule == "WSPT":                   # weight per hour of work
            return -weight[j] / p
        if rule.startswith("ATC"):           # WSPT, damped while the job still has slack
            k = float(rule[4:] or 2)
            slack = max(0.0, due[j] - t - remaining[j])
            return -weight[j] / p * math.exp(-slack / (k * mean_p))
        raise ValueError(rule)

    def key(o, j, t, p):
        value = priority(o, j, t, p)
        if noise:
            value *= 1 + noise * rng.uniform(-1, 1)
        return (j != first, value, j) if first is not None else (value, j)

    for _ in range(n - len(past or {})):
        waiting = [(j, inst.offset[j] + step[j]) for j in range(inst.n_jobs) if step[j] < len(inst.jobs[j])]
        if build != "direct":
            options = [(max(ready[j], free[m]), p, m) for j, o in waiting for m, p in inst.ops[o]]
            if build == "queue":
                begin, _, m = min(options)
                limit = begin + 1                    # only what can start at once
            else:
                limit, _, m = min((t + p, t, m) for t, p, m in options)
            cands = [(j, o, max(ready[j], free[m]), inst.time_on(o, m)) for j, o in waiting
                     if any(a == m for a, _ in inst.ops[o]) and max(ready[j], free[m]) < limit]
            j, o, t, p = min(cands, key=lambda c: key(c[1], c[0], c[2], c[3]))
            end = t + p
        else:
            earliest = {j: min(max(ready[j], free[m]) for m, _ in inst.ops[o]) for j, o in waiting}
            t = min(earliest.values())
            j, o = min(((j, o) for j, o in waiting if earliest[j] == t), key=lambda c: key(c[1], c[0], t, shortest[c[1]]))
            end, m, p = min((max(ready[j], free[m]) + p, m, p) for m, p in inst.ops[o])
        start[o], machine[o], dur[o] = end - p, m, p
        free[m] = ready[j] = end
        remaining[j] -= shortest[o]
        step[j] += 1
    return Schedule(start, machine, dur)


def best_rule(inst: Instance):
    """Best makespan over the five basic rules without waiting: (rule name, schedule). Every search starts here."""
    res = [(dispatch(inst, r), r) for r in MAKESPAN_RULES]
    sched, rule = min(res, key=lambda x: x[0].makespan)
    return rule, sched


def every_rule(inst: Instance, rules, **kw):
    """{name: schedule} for every rule, built in every way."""
    builds = BUILDS if inst.flexible else ["direct", "active"]
    return {r if b == "direct" else f"{r} {b}": dispatch(inst, r, build=b, **kw) for r in rules for b in builds}


def randomised_rules(inst: Instance, runs: int, seed=0, noise=0.4) -> Schedule:
    """Best of many plans from four good rules whose priorities are disturbed at random. The active build is
    left out for the classic job shop, where it was clearly weaker for nearly every rule."""
    rng = random.Random(f"{inst.name}-{seed}")
    builds = BUILDS if inst.flexible else ["direct"]
    best = None
    for i in range(runs):
        rule = ("MWKR", "LRM", "SPT/TWKR", "MOPNR")[i % 4]
        s = dispatch(inst, rule, build=builds[i // 4 % len(builds)], noise=noise, rng=rng)
        if best is None or s.makespan < best.makespan:
            best = s
    return best
