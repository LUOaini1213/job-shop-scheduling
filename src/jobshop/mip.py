"""Disjunctive integer programme, built once and handed unchanged to HiGHS or COPT.

Variables
  s[o]      start of operation o
  C         makespan                      (or T[j], the lateness of job j, for weighted tardiness)
  y[a,b]    1 if a goes before b, for two operations that may share a machine
  x[o,m]    1 if o runs on machine m      (only for operations with a choice of machines)

"Either a before b or b before a" is not linear. It becomes two rows with a large constant M:
  s[a] + p[a] <= s[b] + M * (1 - y)       matters when y = 1, switched off when y = 0
  s[b] + p[b] <= s[a] + M * y             the other way round
M only has to be as large as the row can ever need: the latest possible end of a minus the earliest
possible start of b. Both follow from the job's own operations and from any plan already known (UB).
A larger M is correct on paper, with two drawbacks. For two operations starting together both rows are
off whenever p[b]/M <= y <= 1 - p[a]/M: the larger M, the wider this range of fractional y, and the less
the relaxed problem says about the order. And solvers accept a y that is off by about 1e-6, which times a
very large M can hide a small overlap. In practice HiGHS shrinks a loose M by itself during presolve,
so both versions end up as the same problem (tests/test_exact.py checks this).
"""
from __future__ import annotations

import time
from dataclasses import dataclass

import numpy as np

from .graph import heads, job_links, order_links
from .instance import Instance, Schedule
from .rules import best_rule


@dataclass
class Matrix:
    """min cost*z  s.t.  row_lo <= A z <= row_hi, lo <= z <= hi, some z integer. A is stored by row."""
    cost: list
    lo: list
    hi: list
    integer: list
    row_lo: list
    row_hi: list
    start: list
    index: list
    value: list
    s: list                          # column of s[o]
    x: dict                          # (o, m) -> column
    y: dict                          # (a, b) -> column
    n_ops: int


def windows(inst: Instance, latest_job_end):
    """Earliest start of each operation and latest end, using only the operation's own job."""
    n = inst.n_ops
    pmin = [min(t for _, t in alts) for alts in inst.ops]
    head, tail = [0] * n, [0] * n
    for o in range(n):
        if inst.prev_op(o) >= 0:
            head[o] = head[o - 1] + pmin[o - 1]
    for o in reversed(range(n)):
        if inst.next_op(o) >= 0:
            tail[o] = tail[o + 1] + pmin[o + 1]
    latest_end = [latest_job_end[inst.job_of[o]] - tail[o] for o in range(n)]
    return head, tail, latest_end, pmin


def build(inst: Instance, ub: int, *, due=None, weight=None, tight=True, load_rows=True) -> Matrix:
    """ub is the value of any known plan (makespan, or weighted tardiness when due is given)."""
    n = inst.n_ops
    total = sum(max(t for _, t in alts) for alts in inst.ops)
    if due is None:
        latest_job_end = [ub] * inst.n_jobs
    else:                            # w * (end - due) <= ub  bounds the end of every job
        latest_job_end = [min(total, due[j] + ub // weight[j]) for j in range(inst.n_jobs)]
    head, tail, latest_end, pmin = windows(inst, latest_job_end)
    m = Matrix([], [], [], [], [], [], [0], [], [], [], {}, {}, n)

    def col(cost, lo, hi, integer=False):
        m.cost.append(float(cost)); m.lo.append(float(lo)); m.hi.append(float(hi)); m.integer.append(integer)
        return len(m.cost) - 1

    def row(terms, lo, hi):
        for c, v in terms:
            m.index.append(c); m.value.append(float(v))
        m.start.append(len(m.index)); m.row_lo.append(float(lo)); m.row_hi.append(float(hi))

    inf = float("inf")
    m.s = [col(0, head[o], latest_end[o] - pmin[o]) for o in range(n)]
    for o in range(n):
        if len(inst.ops[o]) > 1:
            for mach, _ in inst.ops[o]:
                m.x[o, mach] = col(0, 0, 1, True)
            row([(m.x[o, mach], 1) for mach, _ in inst.ops[o]], 1, 1)

    def end_terms(o):
        """end of o = s[o] + duration, as (terms, constant)"""
        if len(inst.ops[o]) == 1:
            return [(m.s[o], 1)], inst.ops[o][0][1]
        return [(m.s[o], 1)] + [(m.x[o, mach], t) for mach, t in inst.ops[o]], 0

    for o in range(n):                                              # job order
        if inst.next_op(o) >= 0:
            terms, const = end_terms(o)
            row(terms + [(m.s[o + 1], -1)], -inf, -const)
    last = [inst.offset[j] + len(job) - 1 for j, job in enumerate(inst.jobs)]
    if due is None:
        c = col(1, 0, ub)
        for o in last:
            terms, const = end_terms(o)
            row(terms + [(c, -1)], -inf, -const)
    else:
        for j, o in enumerate(last):
            t = col(weight[j], 0, max(0, latest_job_end[j] - due[j]))
            terms, const = end_terms(o)
            row(terms + [(t, -1)], -inf, due[j] - const)

    can = [[] for _ in range(inst.n_machines)]
    for o in range(n):
        for mach, t in inst.ops[o]:
            can[mach].append((o, t))
    if due is None and load_rows:                                   # a machine needs time for all its work
        for mach, items in enumerate(can):
            if items:
                fixed = sum(t for o, t in items if (o, mach) not in m.x)
                terms = [(m.x[o, mach], t) for o, t in items if (o, mach) in m.x]
                first, rest = min(head[o] for o, _ in items), min(tail[o] for o, _ in items)
                row(terms + [(c, -1)], -inf, -(fixed + first + rest))
    for mach, items in enumerate(can):                              # one operation at a time
        for i, (a, pa) in enumerate(items):
            for b, pb in items[i + 1:]:
                if inst.job_of[a] == inst.job_of[b]:
                    continue                                        # already ordered by the job
                if (a, b) not in m.y:
                    m.y[a, b] = col(0, 0, 1, True)
                y = m.y[a, b]
                for u, pu, v, sign in ((a, pa, b, 1), (b, pb, a, -1)):
                    big = latest_end[u] - pmin[u] + pu - head[v] if tight else total
                    big = max(big, 0)
                    # s[u] + pu - s[v] <= big * (1 - "u before v")  + big * (choices of another machine)
                    terms, rhs = [(m.s[u], 1), (m.s[v], -1)], -pu
                    if sign == 1:
                        terms.append((y, big)); rhs += big
                    else:
                        terms.append((y, -big))
                    for o in (u, v):
                        if (o, mach) in m.x:
                            terms.append((m.x[o, mach], big)); rhs += big
                    row(terms, -inf, rhs)
    return m


def to_schedule(inst: Instance, m: Matrix, z) -> Schedule:
    """Keep only the decisions (machines and orders) and recompute whole-number start times from them."""
    n = inst.n_ops
    machine, dur = [0] * n, [0] * n
    for o in range(n):
        mach, t = max(inst.ops[o], key=lambda mt: z[m.x[o, mt[0]]] if (o, mt[0]) in m.x else 1.0)
        machine[o], dur[o] = mach, t
    seqs = [[] for _ in range(inst.n_machines)]
    for o in sorted(range(n), key=lambda o: (round(z[m.s[o]], 3), o)):
        seqs[machine[o]].append(o)
    jp, js = job_links(inst)
    mp, ms = order_links(seqs, n)
    head, order = heads(jp, js, mp, ms, dur)
    if len(order) != n:
        raise RuntimeError("machine orders read from the solver form a cycle")
    return Schedule(head, machine, dur)


def start_vector(inst: Instance, m: Matrix, sched: Schedule):
    """A known plan as a starting point: (columns, values) for the machine choices and orders."""
    z = {}
    for (o, mach), c in m.x.items():
        z[c] = float(sched.machine[o] == mach)
    for (a, b), c in m.y.items():
        z[c] = float((sched.start[a], sched.start[a] + sched.dur[a]) <= (sched.start[b], sched.start[b] + sched.dur[b]))
    for o in range(inst.n_ops):
        z[m.s[o]] = float(sched.start[o])
    return z


def _value(inst, sched, due, weight):
    if due is None:
        return sched.makespan
    from .tardiness import weighted_tardiness
    return weighted_tardiness(inst, sched, due, weight)


def _known_plan(inst, known, due, weight):
    if known is None:
        if due is not None:
            raise ValueError("pass a known plan for the tardiness objective")
        known = best_rule(inst)[1]
    return known, _value(inst, known, due, weight)


def highs_model(m: Matrix):
    """The matrix as a HiGHS object, nothing solved yet."""
    import highspy
    h = highspy.Highs()
    h.setOptionValue("output_flag", False)
    lp = highspy.HighsLp()
    lp.num_col_, lp.num_row_ = len(m.cost), len(m.row_lo)
    lp.col_cost_, lp.col_lower_, lp.col_upper_ = np.array(m.cost), np.array(m.lo), np.array(m.hi)
    lp.row_lower_, lp.row_upper_ = np.array(m.row_lo), np.array(m.row_hi)
    lp.a_matrix_.format_ = highspy.MatrixFormat.kRowwise
    lp.a_matrix_.start_ = np.array(m.start, dtype=np.int32)
    lp.a_matrix_.index_ = np.array(m.index, dtype=np.int32)
    lp.a_matrix_.value_ = np.array(m.value)
    kinds = highspy.HighsVarType
    lp.integrality_ = [kinds.kInteger if i else kinds.kContinuous for i in m.integer]
    h.passModel(lp)
    return h


def solve_highs(inst: Instance, *, due=None, weight=None, known: Schedule | None = None, time_limit=60.0,
                threads=2, tight=True, load_rows=True, presolve=True) -> dict:
    known, ub = _known_plan(inst, known, due, weight)
    m = build(inst, ub, due=due, weight=weight, tight=tight, load_rows=load_rows)
    h = highs_model(m)
    h.setOptionValue("threads", threads)
    h.setOptionValue("time_limit", float(time_limit))
    h.setOptionValue("random_seed", 0)
    h.setOptionValue("presolve", "choose" if presolve else "off")
    h.setOptionValue("mip_rel_gap", 0.0)
    h.setOptionValue("mip_abs_gap", 0.999)            # all values are whole numbers
    z0 = start_vector(inst, m, known)
    h.setSolution(len(z0), np.array(list(z0), dtype=np.int32), np.array(list(z0.values())))
    t0 = time.perf_counter()
    h.run()
    secs = time.perf_counter() - t0
    info = h.getInfo()
    status = h.modelStatusToString(h.getModelStatus())
    out = {"rows": len(m.row_lo), "columns": len(m.cost), "status": status, "seconds": round(secs, 2),
           "nodes": int(info.mip_node_count), "proven": status == "Optimal", "value": None, "bound": None}
    if np.isfinite(info.mip_dual_bound):
        out["bound"] = max(0, int(np.ceil(info.mip_dual_bound - 1e-6)))
    if info.primal_solution_status == 2:
        sched = to_schedule(inst, m, h.getSolution().col_value)
        out["schedule"], out["value"] = sched, _value(inst, sched, due, weight)
    if out["proven"]:
        out["bound"] = out["value"]
    return out


COPT_LIMIT = 2000            # rows and columns allowed without a licence


def solve_copt(inst: Instance, *, due=None, weight=None, known: Schedule | None = None, time_limit=60.0,
               threads=2) -> dict:
    """Optional cross-check. Only the objective value and whether it is proven are returned."""
    known, ub = _known_plan(inst, known, due, weight)
    m = build(inst, ub, due=due, weight=weight)
    if max(len(m.cost), len(m.row_lo)) > COPT_LIMIT:
        return {"status": "too large for the size-limited version, not run", "proven": False, "value": None}
    import coptpy
    from scipy.sparse import csr_matrix                  # scipy comes with the optional install
    env = coptpy.Envr()
    model = env.createModel("jobshop")
    model.setParam("Logging", 0)
    model.setParam("Threads", threads)
    model.setParam("TimeLimit", float(time_limit))
    model.setParam("RelGap", 0.0)
    model.setParam("AbsGap", 0.999)
    a = csr_matrix((m.value, m.index, m.start), shape=(len(m.row_lo), len(m.cost))).tocsc()
    big = coptpy.COPT.INFINITY
    clip = lambda v: np.clip(np.array(v), -big, big)
    kinds = np.array([coptpy.COPT.BINARY if i else coptpy.COPT.CONTINUOUS for i in m.integer])
    model.loadMatrix(np.array(m.cost), a, clip(m.row_lo), clip(m.row_hi), np.array(m.lo), np.array(m.hi), kinds)
    model.solve()
    out = {"status": "optimal" if model.status == coptpy.COPT.OPTIMAL else "not proven", "value": None,
           "proven": model.status == coptpy.COPT.OPTIMAL}
    if model.hasmipsol:
        sched = to_schedule(inst, m, model.getValues())
        out["schedule"], out["value"] = sched, _value(inst, sched, due, weight)
    return out
