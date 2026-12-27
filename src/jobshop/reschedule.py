"""Re-planning after a machine stop or a rush order.

Everything that started before the event is history and cannot change. Four policies are compared:
  shift       keep machine and order of all work, only move start times later; a rush order goes to
              the front of the queue on every machine it reaches
  free        plan the rest again for the earliest finish, ignoring how much changes
  penalty     the same, but every operation with a new start time or a new machine costs `price` units
  tie         earliest finish first; among equally early plans the one with the fewest changes
"""
from __future__ import annotations

import random
from dataclasses import asdict, dataclass

from .cp import solve_cp
from .graph import heads, job_links, order_links
from .instance import Instance, Schedule
from .rules import MAKESPAN_RULES, MORE_RULES, every_rule

RUSH_SLACK = 1.5


@dataclass(frozen=True)
class Event:
    kind: str                    # "stop" or "rush"
    now: int
    machine: int = -1            # stop: which machine
    length: int = 0              # stop: for how long
    rush_job: int = -1           # rush: the existing job that is ordered once more


def left_shift(inst: Instance, sched: Schedule) -> Schedule:
    """Same machines and orders, every operation as early as possible."""
    return _push(inst, sched.machine_sequences(inst.n_machines), sched.machine, sched.dur, None)


def _push(inst, seqs, machine, dur, release):
    jp, js = job_links(inst)
    mp, ms = order_links(seqs, inst.n_ops)
    head, order = heads(jp, js, mp, ms, dur, release)
    if len(order) != inst.n_ops:
        raise RuntimeError("machine orders form a cycle")
    return Schedule(head, list(machine), list(dur))


def extended(inst: Instance, event: Event) -> Instance:
    """The instance after the event; a rush order is one more job at the end."""
    if event.kind != "rush":
        return inst
    return Instance(inst.name, inst.n_machines, inst.jobs + (inst.jobs[event.rush_job],))


def history(inst: Instance, base: Schedule, event: Event) -> dict:
    """{operation: (machine, start, length)} for work that started before the event. The operation
    running on the stopped machine is paused, so it takes longer by the length of the stop."""
    out = {}
    for o in range(len(base.start)):
        if base.start[o] < event.now:
            d = base.dur[o]
            if event.kind == "stop" and base.machine[o] == event.machine and base.start[o] + d > event.now:
                d += event.length
            out[o] = (base.machine[o], base.start[o], d)
    return out


def rush_due(inst2: Instance, event: Event) -> int:
    work = sum(min(t for _, t in alts) for alts in inst2.jobs[-1])
    return event.now + int(RUSH_SLACK * work)


def shift_only(inst: Instance, base: Schedule, event: Event) -> Schedule:
    inst2 = extended(inst, event)
    past = history(inst, base, event)
    machine, dur, release = list(base.machine), list(base.dur), list(base.start)
    for o, (_, _, d) in past.items():
        dur[o] = d
    if event.kind == "stop":
        for o in range(inst.n_ops):
            if o not in past and machine[o] == event.machine:
                release[o] = max(release[o], event.now + event.length)
    seqs = base.machine_sequences(inst.n_machines)
    if event.kind == "stop":
        return _push(inst, seqs, machine, dur, release)
    sched = _push(inst, seqs, machine, dur, release)
    ready = event.now
    for k, alts in enumerate(inst2.jobs[-1]):
        o = inst.n_ops + k
        options = []
        for m, p in alts:
            i = sum(1 for x in seqs[m] if sched.start[x] < ready or x in past)      # behind work already begun
            before = seqs[m][i - 1] if i else None
            begin = max(ready, sched.start[before] + sched.dur[before]) if i else ready
            options.append((begin + p, m, i, p))
        end, m, i, p = min(options)
        seqs[m].insert(i, o)
        machine.append(m)
        dur.append(p)
        release.append(event.now)
        part = Instance(inst.name, inst.n_machines, inst.jobs + (inst2.jobs[-1][:k + 1],))
        sched = _push(part, seqs, machine, dur, release)
        ready = sched.start[o] + p
    return sched


def keep_order(inst: Instance, base: Schedule, event: Event) -> Schedule:
    """Same machines and orders as the old plan, but open work may also start earlier than planned."""
    past = history(inst, base, event)
    machine, dur = list(base.machine), list(base.dur)
    for o, (_, _, d) in past.items():
        dur[o] = d
    return compact(inst, Schedule(list(base.start), machine, dur), past, event)


def fill_gaps(inst: Instance, base: Schedule, event: Event) -> Schedule:
    """Rush order only: put it into the idle times of the old plan, nothing else moves."""
    start, machine, dur = list(base.start), list(base.machine), list(base.dur)
    ready = event.now
    for alts in inst.jobs[event.rush_job]:
        options = []
        for m, p in alts:
            t = ready
            for s, e in sorted((start[x], start[x] + dur[x]) for x in range(len(start)) if machine[x] == m):
                if e > t:
                    if s - t >= p:
                        break
                    t = e
            options.append((t + p, m, p))
        end, m, p = min(options)
        start.append(end - p)
        machine.append(m)
        dur.append(p)
        ready = end
    return Schedule(start, machine, dur)


def simple_plans(inst: Instance, base: Schedule, event: Event) -> dict:
    """Everything a planner could do without a solver: {name: schedule}."""
    inst2 = extended(inst, event)
    past = history(inst, base, event)
    down = (event.machine, event.now, event.now + event.length) if event.kind == "stop" else None
    kw = dict(past=past, now=event.now, down=down, plan={o: base.start[o] for o in range(inst.n_ops)})
    out = {"shift": shift_only(inst, base, event)}
    out.update(every_rule(inst2, MAKESPAN_RULES + MORE_RULES + ["PLAN"], **kw))
    if event.kind == "stop":
        out["keep order"] = keep_order(inst, base, event)
    else:
        out["fill gaps"] = fill_gaps(inst, base, event)
        rush = every_rule(inst2, MAKESPAN_RULES + MORE_RULES + ["PLAN"], first=inst2.n_jobs - 1, **kw)
        out.update({f"{k} rush first": s for k, s in rush.items()})
    return out


def measure(inst: Instance, base: Schedule, new: Schedule, event: Event) -> dict:
    """What the new plan costs and how much of the old plan it changes."""
    past = history(inst, base, event)
    open_ops = [o for o in range(inst.n_ops) if o not in past]
    moved = {o for o in open_ops if new.machine[o] != base.machine[o]}
    restarted = {o for o in open_ops if new.start[o] != base.start[o]}
    reordered = set(moved)
    for i, a in enumerate(open_ops):
        for b in open_ops[i + 1:]:
            if base.machine[a] == base.machine[b] and new.machine[a] == new.machine[b] \
                    and (base.start[a] < base.start[b]) != (new.start[a] < new.start[b]):
                reordered |= {a, b}
    out = {"makespan": new.makespan, "open_operations": len(open_ops), "changed": len(restarted | moved),
           "start_changed": len(restarted), "order_changed": len(reordered), "machine_changed": len(moved), "rush_late": 0}
    if event.kind == "rush":
        inst2 = extended(inst, event)
        last = inst2.n_ops - 1
        out["rush_late"] = max(0, new.start[last] + new.dur[last] - rush_due(inst2, event))
    return out


def replan(inst: Instance, base: Schedule, event: Event, price, *, work_limit=10.0, wall_limit=300.0):
    """Plan the open operations again with CP-SAT. price = 0 is the `free` policy, price = "tie" the last one."""
    inst2 = extended(inst, event)
    past = history(inst, base, event)
    fallback = shift_only(inst, base, event)
    m = measure(inst, base, fallback, event)
    factor, price = (inst2.n_ops + 1, 1) if price == "tie" else (1, price)
    latest = m["makespan"] + m["rush_late"] + (price * m["changed"] if factor == 1 else 0)
    ceiling = factor * (m["makespan"] + m["rush_late"]) + price * m["changed"]
    r = solve_cp(inst2, horizon=latest, main_weight=factor, work_limit=work_limit, wall_limit=wall_limit, hint=fallback,
                 now=event.now, fixed=past, old_plan={o: (base.machine[o], base.start[o]) for o in range(inst.n_ops)},
                 change_cost=price,
                 down=(event.machine, event.now, event.now + event.length) if event.kind == "stop" else None,
                 rush=(inst2.n_jobs - 1, rush_due(inst2, event), 1) if event.kind == "rush" else None)
    if r["value"] is None or r["value"] > ceiling:
        r["schedule"], r["value"] = fallback, ceiling
    elif price == 0:
        r["schedule"] = compact(inst2, r["schedule"], past, event)
    return r


def compact(inst2, sched, past, event):
    """Keep the new orders but start everything as early as they allow, so that the free policy is not
    charged for idle time the solver left in by chance."""
    release = [event.now] * inst2.n_ops
    for o, (_, s, _) in past.items():
        release[o] = s
    if event.kind == "stop":
        for o in range(inst2.n_ops):
            if o not in past and sched.machine[o] == event.machine:
                release[o] = event.now + event.length
    return _push(inst2, sched.machine_sequences(inst2.n_machines), sched.machine, sched.dur, release)


def draw_events(inst: Instance, base: Schedule, count: int):
    """Random but repeatable events: `count` machine stops and `count` rush orders."""
    out = []
    span = base.makespan
    for kind in ("stop", "rush"):
        rng = random.Random(f"{inst.name}-{kind}-20261227")
        for _ in range(count):
            now = rng.randint(span * 2 // 10, span * 6 // 10)
            if kind == "stop":
                out.append(Event("stop", now, rng.randrange(inst.n_machines), rng.randint(span // 10, span * 3 // 10)))
            else:
                out.append(Event("rush", now, rush_job=rng.randrange(inst.n_jobs)))
    return out


def record(inst: Instance, base: Schedule, event: Event, new: Schedule, label: str) -> dict:
    """Everything the stand-alone checker needs."""
    past = history(inst, base, event)
    rec = {"instance": inst.name, "label": label, "now": event.now,
           "fixed": [[inst.job_of[o], inst.pos_of[o], m, s] for o, (m, s, _) in past.items()],
           "claimed": {"makespan": new.makespan}, "event": asdict(event),
           "rows": new.rows(extended(inst, event))}
    if event.kind == "stop":
        rec["down"] = [event.machine, event.now, event.now + event.length]
    else:
        rec["rush_job"] = event.rush_job
    return rec
