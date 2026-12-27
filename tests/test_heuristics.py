"""Tabu search and its building blocks."""
import itertools
import random

import pytest

from helpers import assert_ok, enumerate_best, tiny
from jobshop.graph import blocks, critical_path, heads, job_links, order_links, tails
from jobshop.instance import Instance, load, published_bounds
from jobshop.rules import TARDINESS_RULES, best_rule, dispatch
from jobshop.tabu import (apply_move, estimate, insertions, n5_moves, n7_moves, simple_lower_bound, swap_links,
                          tabu_flexible, tabu_jobshop, tabu_makespan, tabu_tardiness, _place)
from jobshop.tardiness import due_dates, job_weights, weighted_tardiness


def state(inst, sched):
    jp, js = job_links(inst)
    seqs = sched.machine_sequences(inst.n_machines)
    mp, ms = order_links(seqs, inst.n_ops)
    head, order = heads(jp, js, mp, ms, sched.dur)
    return jp, js, mp, ms, head, tails(js, ms, sched.dur, order), seqs


@pytest.mark.parametrize("seed", range(8))
def test_tabu_finds_the_enumerated_optimum_on_tiny_cases(seed):
    inst = tiny(seed)
    want = enumerate_best(inst)
    assert simple_lower_bound(inst) <= want
    for nb in ("N5", "N7"):
        r = tabu_jobshop(inst, iterations=300, neighbourhood=nb, stall=40)
        assert r["value"] == want
        assert_ok(inst, r["schedule"], claimed={"makespan": want})
    flex = tiny(seed + 50, jobs=2, flexible=True)
    want = enumerate_best(flex)
    r = tabu_flexible(flex, iterations=200, stall=30)
    assert r["value"] == want >= simple_lower_bound(flex)
    assert_ok(flex, r["schedule"], claimed={"makespan": want})


@pytest.mark.parametrize("seed", range(4))
def test_tardiness_tabu_finds_the_enumerated_optimum(seed):
    inst = tiny(seed + 100)
    due, weight = due_dates(inst, "1.0"), [4, 2, 1]
    want = enumerate_best(inst, due, weight)
    r = tabu_tardiness(inst, due, weight, dispatch(inst, "EDD", due, weight), iterations=300, stall=40)
    assert r["value"] == want
    assert_ok(inst, r["schedule"], claimed={"weighted_tardiness": want}, due=due, weight=weight)


def test_heads_tails_and_critical_path_by_hand():
    # job 0: machine 0 for 3, machine 1 for 2; job 1: machine 0 for 2, machine 1 for 4; job 0 first on both
    inst = Instance("hand", 2, ((((0, 3),), ((1, 2),)), (((0, 2),), ((1, 4),))))
    jp, js = job_links(inst)
    mp, ms = order_links([[0, 2], [1, 3]], 4)
    head, order = heads(jp, js, mp, ms, [3, 2, 2, 4])
    assert head == [0, 3, 3, 5] and tails(js, ms, [3, 2, 2, 4], order) == [6, 4, 4, 0]
    path = critical_path(jp, mp, head, [3, 2, 2, 4], 3, lambda a, b: b)
    assert path == [0, 1, 3] and blocks(path, [0, 1, 0, 1]) == [[0], [1, 3]]
    _, order = heads(jp, js, *order_links([[2, 0], [1, 3]], 4), [3, 2, 2, 4])
    assert len(order) == 4
    cyc = Instance("cycle", 2, ((((0, 1),), ((1, 1),)), (((1, 1),), ((0, 1),))))
    _, order = heads(*job_links(cyc), *order_links([[3, 0], [1, 2]], 4), [1] * 4)
    assert len(order) < 4


def test_n5_uses_block_edges_only():
    key = lambda moves: {(m[0], m[1], tuple(m[2])) for m in moves}
    assert key(n5_moves([[1, 2, 3, 4], [5, 6, 7, 8], [9, 10, 11]])) == {
        ("after", 3, (4,)), ("after", 5, (6,)), ("after", 7, (8,)), ("after", 9, (10,))}
    assert n5_moves([[1, 2, 3]]) == []                     # a single block: nothing can help
    assert key(n5_moves([[1, 2], [3, 4], [5]])) == {("after", 1, (2,)), ("after", 3, (4,))}


def test_moving_non_critical_work_never_shortens_the_plan():
    """The reason for looking at the critical path only, checked on every neighbouring swap of a plan."""
    inst = load("la01")
    s = best_rule(inst)[1]
    jp, js, mp, ms, head, tail, seqs = state(inst, s)
    ends = [o for o in range(inst.n_ops) if head[o] + s.dur[o] == s.makespan]
    path = critical_path(jp, mp, head, s.dur, ends[0], lambda a, b: b)
    edges = {(b[i], b[i + 1]) for b in blocks(path, s.machine) for i in range(len(b) - 1)}
    n5 = {(m[1], m[2][0]) for m in n5_moves(blocks(path, s.machine))}
    others = 0
    for seq in seqs:
        for a, b in zip(seq, seq[1:]):
            swap_links(mp, ms, a, b)
            h, order = heads(jp, js, mp, ms, s.dur)
            swap_links(mp, ms, b, a)
            if len(order) < inst.n_ops:
                continue
            shorter = max(h[o] + s.dur[o] for o in range(inst.n_ops)) < s.makespan
            if (a, b) not in n5:
                others += 1
                assert not shorter
    assert others > 20 and n5 and edges


def test_estimate_is_exact_enough_and_moves_are_acyclic():
    inst = load("la16")
    rng = random.Random(1)
    s = best_rule(inst)[1]
    seqs = s.machine_sequences(inst.n_machines)
    jp, js = job_links(inst)
    below = exact = total = 0
    for _ in range(150):
        mp, ms = order_links(seqs, inst.n_ops)
        head, order = heads(jp, js, mp, ms, s.dur)
        assert len(order) == inst.n_ops
        tail = tails(js, ms, s.dur, order)
        cmax = max(head[o] + s.dur[o] for o in range(inst.n_ops))
        end = next(o for o in range(inst.n_ops) if head[o] + s.dur[o] == cmax)
        blks = blocks(critical_path(jp, mp, head, s.dur, end, lambda a, b: b), s.machine)
        for mv in n7_moves(blks, head, tail, s.dur, jp, js):
            trial = [q[:] for q in seqs]
            apply_move(trial[s.machine[mv[1]]], mv)
            mp2, ms2 = order_links(trial, inst.n_ops)
            h, od = heads(jp, js, mp2, ms2, s.dur)
            assert len(od) == inst.n_ops                                   # never a cycle
            q = tails(js, ms2, s.dur, od)
            real = max(h[o] + s.dur[o] for o in range(inst.n_ops))
            est = estimate(mv, head, tail, s.dur, jp, js, mp, ms)
            total += 1
            below += est <= real
            exact += est == real
            if len(mv[2]) == 1:
                chain = max(h[o] + s.dur[o] + q[o] for o in [mv[1]] + mv[2])
                assert est == chain <= real                                # swaps: exactly the chain through the pair
        swaps = n5_moves(blks)
        mv = rng.choice(swaps)
        apply_move(seqs[s.machine[mv[1]]], mv)
    assert total > 500 and exact / total > 0.6 and below / total > 0.9


def test_insertion_value_is_exact_and_never_makes_a_cycle():
    inst = load("mk01")
    rng = random.Random(3)
    s = best_rule(inst)[1]
    machine, dur, seqs = list(s.machine), list(s.dur), s.machine_sequences(inst.n_machines)
    jp, js = job_links(inst)
    moved = 0
    for _ in range(60):
        mp, ms = order_links(seqs, inst.n_ops)
        o = rng.randrange(inst.n_ops)
        before = (mp[:], ms[:], dur[:])
        opts = insertions(inst, o, seqs, machine, dur, jp, js, mp, ms)
        assert (mp, ms, dur) == before                                     # evaluation leaves the plan alone
        for c in opts:
            sq, mc, du = [q[:] for q in seqs], machine[:], dur[:]
            _place(sq, mc, du, c)
            h, od = heads(jp, js, *order_links(sq, inst.n_ops), du)
            assert len(od) == inst.n_ops
            assert max(h[x] + du[x] for x in range(inst.n_ops)) == c[0]
        if opts:
            _place(seqs, machine, dur, rng.choice(opts))
            moved += 1
    assert moved > 40


def test_quality_and_repeatability_on_known_cases():
    best = published_bounds()["makespan"]
    for name, its in (("ft06", 300), ("la01", 300), ("la05", 300), ("mk01", 250)):
        inst = load(name)
        a, b = tabu_makespan(inst, seed=1, iterations=its), tabu_makespan(inst, seed=1, iterations=its)
        assert a["value"] == b["value"] and a["schedule"].start == b["schedule"].start
        assert_ok(inst, a["schedule"], claimed={"makespan": a["value"]})
        assert best[name][0] <= a["value"] <= best[name][1] * 1.05
        assert a["value"] < best_rule(inst)[1].makespan or a["value"] == best[name][0]
    inst = load("la16")
    values = {tabu_jobshop(inst, seed=s, iterations=400)["value"] for s in range(4)}
    assert len(values) > 1 and max(values) <= 945 * 1.08                    # seeds differ, quality holds
    loose = tabu_jobshop(inst, seed=0, iterations=400, neighbourhood="N5", any_swap=True)["value"]
    assert loose > max(values)


def test_tardiness_values_rules_and_convention():
    inst = load("la16")
    due, weight = due_dates(inst, "1.3"), job_weights(10)
    assert weight == [4, 4, 2, 2, 2, 2, 2, 2, 1, 1]
    assert due[0] == 13 * sum(a[0][1] for a in inst.jobs[0]) // 10
    assert due_dates(Instance("x", 1, ((((0, 100),),), (((0, 99),),))), "1.3") == [130, 128]       # cut, not rounded
    scores = {r: weighted_tardiness(inst, dispatch(inst, r, due, weight), due, weight) for r in TARDINESS_RULES + ["SPT"]}
    start = dispatch(inst, "ATC", due, weight)
    r = tabu_tardiness(inst, due, weight, start, iterations=400)
    assert_ok(inst, r["schedule"], claimed={"weighted_tardiness": r["value"]}, due=due, weight=weight)
    assert r["value"] < min(scores.values())
    hand = Instance("one machine", 1, ((((0, 2),),), (((0, 3),),), (((0, 1),),)))
    d, w = [6, 3, 1], [1, 5, 1]
    assert dispatch(hand, "EDD", d, w).start == [4, 1, 0]
    assert dispatch(hand, "WSPT", d, w).start == [4, 0, 3]
    assert dispatch(hand, "ATC", d, w).start == [4, 0, 3]


def test_swap_links_matches_sequences():
    for a, b, c, d in itertools.permutations(range(4)):
        mp, ms = order_links([[a, b, c, d]], 4)
        swap_links(mp, ms, b, c)
        assert (mp, ms) == order_links([[a, c, b, d]], 4)
        swap_links(mp, ms, a, c)
        assert (mp, ms) == order_links([[c, a, b, d]], 4)


def test_worked_example_one_swap_reaches_the_optimum():
    """Three jobs, two machines: 14 with LPT, 12 after swapping the last two operations of the first block."""
    inst = Instance("example", 2, ((((0, 3),), ((1, 4),)), (((0, 2),), ((1, 5),)), (((1, 3),), ((0, 4),))))
    s = dispatch(inst, "LPT")
    jp, js, mp, ms, head, tail, seqs = state(inst, s)
    assert s.makespan == 14 and seqs == [[0, 5, 2], [4, 1, 3]]
    path = critical_path(jp, mp, head, s.dur, 3, lambda a, b: b)
    assert path == [0, 5, 2, 3]
    moves = n5_moves(blocks(path, s.machine))
    assert moves == [("after", 5, [2])]                     # J3 behind J2 on machine 1, nothing else
    assert estimate(moves[0], head, tail, s.dur, jp, js, mp, ms) <= 12
    apply_move(seqs[0], moves[0])
    h, _ = heads(jp, js, *order_links(seqs, inst.n_ops), s.dur)
    assert max(h[o] + s.dur[o] for o in range(6)) == 12 == enumerate_best(inst) == simple_lower_bound(inst)
