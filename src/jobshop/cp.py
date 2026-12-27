"""Constraint programming model (OR-Tools CP-SAT) for planning and re-planning.

Each operation is an interval (start, length, end) and each machine carries a "no two intervals
overlap" rule, so no order variables and no big M are needed. The solver narrows the possible start
times of the intervals and learns from dead ends.
"""
from __future__ import annotations

import time

from ortools.sat.python import cp_model

from .instance import Instance, Schedule
from .rules import best_rule


def solve_cp(inst: Instance, *, due=None, weight=None, horizon=None, work_limit=60.0, wall_limit=900.0,
             seed=0, known_value=None, hint: Schedule | None = None, now=0, fixed=None, down=None,
             old_plan=None, change_cost=0, main_weight=1, rush=None) -> dict:
    """Plan `inst`.

    due, weight   minimise weighted tardiness instead of the makespan
    work_limit    limit in CP-SAT's deterministic time, so a repeated run stops at the same point
    wall_limit    safety stop in seconds; a result cut off by it is marked wall_limited and may not repeat
    now, fixed    re-planning: fixed[o] = (machine, start, length) is history, all else starts at `now` or later
    down          (machine, from, to): stopped machine
    old_plan      {o: (machine, start)}; with change_cost, every operation that gets another start or another
                  machine costs that much
    known_value   value of a known plan; limits how late each job can end when tardiness is minimised
    main_weight   factor on everything except the changes; larger than the number of operations means that
                  changes only decide between plans that are otherwise equally good
    rush          (job, due, weight): lateness of the rush order, added to the makespan
    """
    fixed = fixed or {}
    if horizon is None:
        horizon = (sum(max(t for _, t in a) for a in inst.ops) + now + (down[2] - down[1] if down else 0)
                   if (due or fixed or now) else best_rule(inst)[1].makespan)
    model = cp_model.CpModel()
    start, end, pick = [], [], {}
    on = [[] for _ in range(inst.n_machines)]
    for o in range(inst.n_ops):
        if o in fixed:
            mach, s, d = fixed[o]
            start.append(model.new_constant(s))
            end.append(model.new_constant(s + d))
            on[mach].append(model.new_fixed_size_interval_var(s, d, f"i{o}"))
            continue
        s = model.new_int_var(now, horizon, f"s{o}")
        latest = horizon
        if due is not None and known_value is not None:
            latest = min(horizon, due[inst.job_of[o]] + known_value // weight[inst.job_of[o]])
        e = model.new_int_var(now, latest, f"e{o}")
        start.append(s)
        end.append(e)
        if len(inst.ops[o]) == 1:
            mach, d = inst.ops[o][0]
            on[mach].append(model.new_interval_var(s, d, e, f"i{o}"))
        else:
            for mach, d in inst.ops[o]:
                x = pick[o, mach] = model.new_bool_var(f"x{o}_{mach}")
                on[mach].append(model.new_optional_interval_var(s, d, e, x, f"i{o}_{mach}"))
            model.add_exactly_one(pick[o, mach] for mach, _ in inst.ops[o])
    if down:
        # operations running at the moment of the stop are part of `fixed` with their longer duration
        begin = max([down[1]] + [s + d for m, s, d in fixed.values() if m == down[0]])
        if begin < down[2]:
            on[down[0]].append(model.new_fixed_size_interval_var(begin, down[2] - begin, "down"))
    for o in range(inst.n_ops):
        if inst.next_op(o) >= 0:
            model.add(start[o + 1] >= end[o])
    for items in on:
        model.add_no_overlap(items)
    last = [inst.offset[j] + len(job) - 1 for j, job in enumerate(inst.jobs)]
    terms = []
    if due is None:
        cmax = model.new_int_var(0, horizon, "cmax")
        for o in last:
            model.add(cmax >= end[o])
        if inst.flexible and not fixed:                  # each machine needs time for all work given to it
            for mach in range(inst.n_machines):
                model.add(cmax >= sum(pick[o, mach] * inst.time_on(o, mach) for o in range(inst.n_ops)
                                      if (o, mach) in pick)
                          + sum(inst.ops[o][0][1] for o in range(inst.n_ops)
                                if len(inst.ops[o]) == 1 and inst.ops[o][0][0] == mach))
        terms.append(cmax)
    else:
        for j, o in enumerate(last):
            late = model.new_int_var(0, max(0, horizon - due[j]), f"late{j}")
            model.add(late >= end[o] - due[j])
            terms.append(weight[j] * late)
    if rush:
        late = model.new_int_var(0, horizon, "rush_late")
        model.add(late >= end[last[rush[0]]] - rush[1])
        terms.append(rush[2] * late)
    terms = [main_weight * t for t in terms]
    if change_cost and old_plan:
        for o, (mach, s0) in old_plan.items():
            if o not in fixed:
                same = model.new_bool_var(f"same{o}")
                model.add(start[o] == s0).only_enforce_if(same)
                if (o, mach) in pick:
                    model.add_implication(same, pick[o, mach])
                terms.append(change_cost * (1 - same))
    model.minimize(sum(terms))
    if hint:
        for o in range(inst.n_ops):
            if o not in fixed:
                model.add_hint(start[o], hint.start[o])
                for mach, _ in inst.ops[o]:
                    if (o, mach) in pick:
                        model.add_hint(pick[o, mach], hint.machine[o] == mach)
    solver = cp_model.CpSolver()
    solver.parameters.random_seed = seed
    solver.parameters.max_deterministic_time = work_limit
    solver.parameters.max_time_in_seconds = wall_limit
    # Both settings were chosen on the tuning instances (orb, mk11-mk15) and give repeatable runs.
    if inst.flexible:
        solver.parameters.num_workers = 2
        solver.parameters.interleave_search = True
    else:
        solver.parameters.num_workers = 1
        solver.parameters.linearization_level = 0
        solver.parameters.use_strong_propagation_in_disjunctive = True
        solver.parameters.use_dynamic_precedence_in_disjunctive = True
    t0 = time.perf_counter()
    status = solver.solve(model)
    secs = time.perf_counter() - t0
    out = {"status": solver.status_name(status), "proven": status == cp_model.OPTIMAL, "value": None,
           "bound": None, "seconds": round(secs, 2), "work": round(solver.response_proto.deterministic_time, 2),
           "wall_limited": status != cp_model.OPTIMAL and solver.response_proto.deterministic_time < 0.98 * work_limit}
    if status in (cp_model.OPTIMAL, cp_model.FEASIBLE):
        machine, dur = [0] * inst.n_ops, [0] * inst.n_ops
        for o in range(inst.n_ops):
            if o in fixed:
                machine[o], _, dur[o] = fixed[o]
            else:
                machine[o], dur[o] = next((m, t) for m, t in inst.ops[o]
                                          if len(inst.ops[o]) == 1 or solver.value(pick[o, m]))
        out["schedule"] = Schedule([int(solver.value(v)) for v in start], machine, dur)
        out["value"] = round(solver.objective_value)
        out["bound"] = round(solver.best_objective_bound)
    return out
