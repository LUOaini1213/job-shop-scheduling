"""Re-planning: history stays, the stop is respected, and the exact policy matches enumeration."""
import pytest

from helpers import assert_ok, enumerate_best, plain, tiny
from jobshop.check import check, check_record
from jobshop.cp import solve_cp
from jobshop.instance import Instance, Schedule, load
from jobshop.reschedule import (Event, draw_events, extended, fill_gaps, history, keep_order, left_shift, measure, record,
                                replan, rush_due, shift_only, simple_plans)
from jobshop.rules import best_rule


def ok(inst, base, event, new):
    assert check_like_record(inst, base, event, new) == []


def check_like_record(inst, base, event, new):
    past = history(inst, base, event)
    down = (event.machine, event.now, event.now + event.length) if event.kind == "stop" else None
    inst2 = extended(inst, event)
    return check(plain(inst2), new.rows(inst2), down=down, now=event.now, claimed={"makespan": new.makespan},
                 fixed={(inst.job_of[o], inst.pos_of[o]): (m, s) for o, (m, s, _) in past.items()})[0]


# job 0: machine 0 for 4, machine 1 for 3.  job 1: machine 0 for 2, machine 1 for 5.
HAND = Instance("hand", 2, ((((0, 4),), ((1, 3),)), (((0, 2),), ((1, 5),))))
BASE = Schedule([0, 4, 4, 7], [0, 1, 0, 1], [4, 3, 2, 5])


def test_shift_only_by_hand():
    # machine 0 stops from 1 to 6 while job 0 is on it: 3 hours of work are left, done at 9
    e = Event("stop", 1, machine=0, length=5)
    new = shift_only(HAND, BASE, e)
    assert (new.start, new.dur) == ([0, 9, 9, 12], [9, 3, 2, 5])
    ok(HAND, BASE, e, new)
    assert measure(HAND, BASE, new, e) == {"makespan": 17, "open_operations": 3, "changed": 3, "start_changed": 3,
                                           "order_changed": 0, "machine_changed": 0, "rush_late": 0}
    # machine 1 stops from 5 to 6: job 0 runs there from 4, so everything behind it moves by 1
    e = Event("stop", 5, machine=1, length=1)
    assert shift_only(HAND, BASE, e).start == [0, 4, 4, 8]
    # an idle machine that stops: work waits until it is back
    e = Event("stop", 3, machine=1, length=4)
    assert shift_only(HAND, BASE, e).start == [0, 7, 4, 10]
    # a stop that touches nothing changes nothing
    e = Event("stop", 6, machine=0, length=9)
    assert shift_only(HAND, BASE, e).start == BASE.start


def test_shift_only_never_starts_earlier_than_planned():
    planned_late = Schedule([0, 4, 4, 9], BASE.machine, BASE.dur)          # the last operation could start at 7
    e = Event("stop", 5, machine=0, length=1)
    assert shift_only(HAND, planned_late, e).start == [0, 4, 4, 9]


def test_rush_order_goes_to_the_front_by_hand():
    # job 1 is ordered again at time 1. Machine 0 is busy until 4, then the rush order goes first (4 to 6)
    # and the planned work waits until 6. On machine 1 job 0 is running from 4 to 7, then the rush order.
    e = Event("rush", 1, rush_job=1)
    new = shift_only(HAND, BASE, e)
    assert new.start == [0, 4, 6, 12, 4, 7]
    ok(HAND, BASE, e, new)
    assert rush_due(extended(HAND, e), e) == 1 + 10
    assert measure(HAND, BASE, new, e)["rush_late"] == 12 - 11
    late = Schedule(new.start[:4] + [4, 19], new.machine, new.dur)
    assert measure(HAND, BASE, late, e)["rush_late"] == 24 - 11


def test_measure_counts_flipped_pairs_and_machine_changes():
    e = Event("stop", 0, machine=0, length=0)
    flipped = Schedule([2, 6, 0, 9], [0, 1, 0, 1], [4, 3, 2, 5])
    m = measure(HAND, BASE, flipped, e)
    assert (m["changed"], m["start_changed"], m["order_changed"], m["machine_changed"]) == (4, 4, 2, 0)
    other = Schedule([0, 4, 4, 7], [0, 1, 1, 1], [4, 3, 2, 5])
    m = measure(HAND, BASE, other, e)
    assert (m["changed"], m["start_changed"], m["order_changed"], m["machine_changed"]) == (1, 0, 1, 1)


@pytest.mark.parametrize("seed", range(8))
def test_free_replan_matches_enumeration(seed):
    inst = tiny(seed + 200)
    base = solve_cp(inst)["schedule"]
    base = left_shift(inst, base)
    now = base.makespan // 3
    e = Event("stop", now, machine=seed % 3, length=4)
    past = history(inst, base, e)
    op = lambda o: (inst.job_of[o], inst.pos_of[o])
    release = {op(o): now + (4 if inst.ops[o][0][0] == e.machine else 0) for o in range(inst.n_ops) if o not in past}
    want = enumerate_best(inst, release=release, fixed={op(o): s for o, (_, s, _) in past.items()},
                          longer={op(o): d - base.dur[o] for o, (_, _, d) in past.items()})
    r = replan(inst, base, e, 0)
    assert r["proven"] and r["schedule"].makespan == want
    ok(inst, base, e, r["schedule"])
    assert want <= shift_only(inst, base, e).makespan
    tie = replan(inst, base, e, "tie")["schedule"]
    ok(inst, base, e, tie)
    assert tie.makespan == want
    assert measure(inst, base, tie, e)["changed"] <= measure(inst, base, r["schedule"], e)["changed"]


def no_idle_time(inst, base, e, new):
    """In the free policy every open operation starts as soon as its job, its machine and the event allow."""
    inst2, past = extended(inst, e), history(inst, base, e)
    end = [s + d for s, d in zip(new.start, new.dur)]
    before = {b: a for seq in new.machine_sequences(inst.n_machines) for a, b in zip(seq, seq[1:])}
    for o in range(inst2.n_ops):
        if o not in past:
            waits = [e.now] + [end[p] for p in (before.get(o, -1), inst2.prev_op(o)) if p >= 0]
            if e.kind == "stop" and new.machine[o] == e.machine:
                waits.append(e.now + e.length)
            assert new.start[o] == max(waits)


@pytest.mark.parametrize("name", ["la01", "mk01"])
def test_policies_on_real_instances(name):
    inst = load(name)
    base = left_shift(inst, best_rule(inst)[1])
    assert_ok(inst, base)
    events = draw_events(inst, base, 2)
    assert events == draw_events(inst, base, 2) and [e.kind for e in events] == ["stop", "stop", "rush", "rush"]
    for e in events[1:3]:
        span = base.makespan
        assert span * 2 // 10 <= e.now <= span * 6 // 10
        plans = {"shift": shift_only(inst, base, e)}
        plans.update({p: replan(inst, base, e, p, work_limit=0.4)["schedule"] for p in ((0, 5, "tie") if name == "la01" else (0, 5))})
        cost = {}
        for label, new in plans.items():
            ok(inst, base, e, new)
            assert check_record(record(inst, base, e, new, str(label))) == []
            m = measure(inst, base, new, e)
            cost[label] = (m["makespan"] + m["rush_late"], m["changed"])
        assert cost[0][0] <= cost["shift"][0]
        no_idle_time(inst, base, e, plans[0])
        assert sum(x * y for x, y in zip(cost[5], (1, 5))) <= sum(x * y for x, y in zip(cost["shift"], (1, 5)))
        assert cost[5][1] < cost[0][1]
        if "tie" in cost:
            assert cost["tie"][0] == cost[0][0] and cost["tie"][1] < cost[0][1]    # as early, fewer changes
        rec = record(inst, base, e, plans["shift"], "x")
        rec["now"] += 10 ** 6
        assert check_record(rec) != []


def test_a_new_machine_costs_as_much_as_a_new_start_time():
    """Machine 0 stops while its next operation could move to machine 1 at the same moment. Without a price on
    the machine the move would look free; with it the solver has to count one change."""
    inst = Instance("move", 2, ((((0, 2),), ((0, 3), (1, 3))), (((1, 2),), ((1, 1),))))
    base = Schedule([0, 2, 0, 5], [0, 0, 1, 1], [2, 3, 2, 1])
    e = Event("stop", 2, machine=0, length=9)
    for price in (1, 5, "tie"):
        r = replan(inst, base, e, price)
        m = measure(inst, base, r["schedule"], e)
        ok(inst, base, e, r["schedule"])
        assert r["proven"] and (m["makespan"], m["changed"], m["start_changed"], m["machine_changed"]) == (6, 1, 0, 1)
        assert r["value"] == (6 * 5 + 1 if price == "tie" else 6 + price)


@pytest.mark.parametrize("name", ["la01", "mk01"])
def test_solver_value_equals_finish_plus_priced_changes(name):
    inst = load(name)
    base = left_shift(inst, best_rule(inst)[1])
    for e in draw_events(inst, base, 1):
        r = replan(inst, base, e, 2, work_limit=0.3)
        m = measure(inst, base, r["schedule"], e)
        assert r["value"] == m["makespan"] + m["rush_late"] + 2 * m["changed"]


def test_keep_order_and_fill_gaps_by_hand():
    late = Schedule([0, 4, 4, 9], BASE.machine, BASE.dur)
    assert keep_order(HAND, late, Event("stop", 5, machine=0, length=1)).start == [0, 4, 4, 7]
    # job 1 again at time 1: machine 0 is free from 6, machine 1 from 12
    new = fill_gaps(HAND, BASE, Event("rush", 1, rush_job=1))
    assert new.start == BASE.start + [6, 12] and new.machine == BASE.machine + [0, 1]
    # a gap of 2 between 4 and 6 is used
    gap = Schedule([0, 4, 6, 8], BASE.machine, BASE.dur)
    assert fill_gaps(HAND, gap, Event("rush", 1, rush_job=1)).start == [0, 4, 6, 8, 4, 13]


@pytest.mark.parametrize("name", ["la01", "mk01"])
def test_simple_plans_are_feasible_and_never_beat_the_proven_optimum(name):
    inst = load(name)
    base = left_shift(inst, best_rule(inst)[1])
    for e in draw_events(inst, base, 1):
        plans = simple_plans(inst, base, e)
        assert len(plans) > 30 and {"shift", "PLAN"} < set(plans)
        for new in plans.values():
            ok(inst, base, e, new)
        r = replan(inst, base, e, 0, work_limit=2.0)
        assert r["proven"]
        cost = lambda m: m["makespan"] + m["rush_late"]
        assert min(cost(measure(inst, base, s, e)) for s in plans.values()) >= r["value"]
        if e.kind == "rush":
            assert measure(inst, base, plans["fill gaps"], e)["changed"] == 0
