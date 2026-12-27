"""Dispatching rules: whenever a machine is free, pick the next operation from its queue by one simple number.

The clock never leaves a machine idle while work it could start is waiting. For the flexible job shop
the chosen operation goes to the machine that finishes it first.
"""
from __future__ import annotations

import math

from .instance import Instance, Schedule

MAKESPAN_RULES = ["SPT", "LPT", "MWKR", "LWKR", "FIFO"]
TARDINESS_RULES = ["EDD", "WSPT", "ATC"]


def dispatch(inst: Instance, rule: str, due=None, weight=None, k_atc=2.0) -> Schedule:
    n = inst.n_ops
    start, machine, dur = [0] * n, [0] * n, [0] * n
    free = [0] * inst.n_machines
    ready = [0] * inst.n_jobs
    step = [0] * inst.n_jobs
    shortest = [min(t for _, t in alts) for alts in inst.ops]
    remaining = [sum(shortest[inst.offset[j] + k] for k in range(len(job))) for j, job in enumerate(inst.jobs)]
    mean_p = sum(shortest) / n

    def priority(o, j, t):
        p = shortest[o]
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
        if rule == "EDD":                    # earliest due date first
            return due[j]
        if rule == "WSPT":                   # weight per hour of work
            return -weight[j] / p
        if rule == "ATC":                    # WSPT, damped while the job still has slack
            slack = max(0.0, due[j] - t - remaining[j])
            return -weight[j] / p * math.exp(-slack / (k_atc * mean_p))
        raise ValueError(rule)

    for _ in range(n):
        best_t, cands = None, []
        for j, job in enumerate(inst.jobs):
            if step[j] == len(job):
                continue
            t = min(max(ready[j], free[m]) for m, _ in job[step[j]])
            if best_t is None or t < best_t:
                best_t, cands = t, [j]
            elif t == best_t:
                cands.append(j)
        j = min(cands, key=lambda j: (priority(inst.offset[j] + step[j], j, best_t), j))
        o = inst.offset[j] + step[j]
        end, m, p = min((max(ready[j], free[m]) + p, m, p) for m, p in inst.ops[o])
        start[o], machine[o], dur[o] = end - p, m, p
        free[m] = ready[j] = end
        remaining[j] -= shortest[o]
        step[j] += 1
    return Schedule(start, machine, dur)


def best_rule(inst: Instance):
    """Best makespan over the rules: (rule name, schedule)."""
    res = [(dispatch(inst, r), r) for r in MAKESPAN_RULES]
    sched, rule = min(res, key=lambda x: x[0].makespan)
    return rule, sched
