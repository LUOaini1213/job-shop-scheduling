"""Exact models against enumeration, against each other and against published optima."""
import importlib.util

import pytest

from helpers import assert_ok, enumerate_best, tiny
from jobshop.cp import solve_cp
from jobshop.instance import load, published_bounds
from jobshop.mip import build, highs_model, solve_copt, solve_highs
from jobshop.rules import best_rule, dispatch
from jobshop.tardiness import due_dates, job_weights, weighted_tardiness

HAS_COPT = importlib.util.find_spec("coptpy") is not None


def copt(inst, **kw):
    return [solve_copt(inst, **kw)] if HAS_COPT else []


@pytest.mark.parametrize("seed", range(6))
def test_jobshop_matches_enumeration(seed):
    inst = tiny(seed)
    want = enumerate_best(inst)
    for r in [solve_highs(inst), solve_highs(inst, tight=False), solve_highs(inst, load_rows=False),
              solve_highs(inst, tight=False, presolve=False), solve_cp(inst)] + copt(inst):
        assert r["proven"] and r["value"] == want == r.get("bound", want)
        assert_ok(inst, r["schedule"], claimed={"makespan": want})


@pytest.mark.parametrize("seed", range(6))
def test_flexible_matches_enumeration(seed):
    inst = tiny(seed + 50, jobs=2, flexible=True)
    assert inst.flexible
    want = enumerate_best(inst)
    for r in [solve_highs(inst), solve_cp(inst)] + copt(inst):
        assert r["proven"] and r["value"] == want
        assert_ok(inst, r["schedule"], claimed={"makespan": want})


@pytest.mark.parametrize("seed", range(6))
def test_tardiness_matches_enumeration(seed):
    inst = tiny(seed + 100)
    due, weight = due_dates(inst, "1.0"), [4, 2, 1]
    want = enumerate_best(inst, due, weight)
    known = dispatch(inst, "EDD", due, weight)
    ub = weighted_tardiness(inst, known, due, weight)
    for r in [solve_highs(inst, due=due, weight=weight, known=known),
              solve_cp(inst, due=due, weight=weight), solve_cp(inst, due=due, weight=weight, known_value=ub)] \
            + copt(inst, due=due, weight=weight, known=known):
        assert r["proven"] and r["value"] == want
        assert_ok(inst, r["schedule"], claimed={"weighted_tardiness": want}, due=due, weight=weight)


def test_ft06_three_solvers_agree():
    inst = load("ft06")
    want = published_bounds()["makespan"]["ft06"][0]
    results = [solve_highs(inst), solve_cp(inst)] + copt(inst)
    for r in results:
        assert r["proven"] and r["value"] == want
        assert_ok(inst, r["schedule"], claimed={"makespan": want})


@pytest.mark.skipif(not HAS_COPT, reason="coptpy is optional")
def test_copt_refuses_oversized_model():
    r = solve_copt(load("la36"))
    assert r["value"] is None and "too large" in r["status"]


def test_big_m_is_never_larger_than_needed():
    """Tight M: with the row switched off, the worst case allowed by the bounds just fits."""
    inst = load("ft06")
    m = build(inst, best_rule(inst)[1].makespan)
    loose = build(inst, best_rule(inst)[1].makespan, tight=False)
    total = sum(a[0][1] for a in inst.ops)
    slack_rows = 0
    pair_rows = range(len(m.row_lo) - 2 * len(m.y), len(m.row_lo))
    for r in pair_rows:
        a, b, y = m.index[m.start[r]:m.start[r + 1]]
        coef = m.value[m.start[r] + 2]
        off_rhs = m.row_hi[r] - (coef if coef < 0 else 0)          # right-hand side with the row switched off
        worst = m.hi[a] - m.lo[b]                                  # largest s[a] - s[b] the bounds allow
        assert worst <= off_rhs                                    # valid
        slack_rows += worst < off_rhs
        assert abs(coef) <= abs(loose.value[loose.start[r] + 2]) == total
    assert slack_rows <= len(pair_rows) // 4                       # tight except where M was cut off at 0


def test_highs_presolve_shrinks_a_loose_big_m_to_the_tight_one():
    """Why both versions need the same number of nodes: after presolve they are the same problem."""
    inst = load("la01")
    ub = best_rule(inst)[1].makespan
    raw, reduced = [], []
    for tight in (True, False):
        m = build(inst, ub, tight=tight)
        raw.append(max(abs(v) for v in m.value))
        h = highs_model(m)
        h.presolve()
        lp = h.getPresolvedLp()
        reduced.append((lp.num_row_, lp.num_col_, list(lp.a_matrix_.value_), list(lp.row_upper_)))
    assert raw[1] > 3 * raw[0]
    assert reduced[0] == reduced[1]
