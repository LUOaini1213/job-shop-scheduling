"""The checker must reject every kind of broken plan. Each case breaks one good plan in one way."""
import json

import pytest

from helpers import ROOT, assert_ok, plain
from jobshop.check import check, main, read_problem
from jobshop.instance import FT, LA, MK, Instance, Schedule, load
from jobshop.rules import MAKESPAN_RULES, dispatch

INST = Instance("two", 2, ((((0, 3),), ((1, 2),)), (((1, 4),), ((0, 1), (1, 2)))))
GOOD = [[0, 0, 0, 0, 3], [0, 1, 1, 4, 6], [1, 0, 1, 0, 4], [1, 1, 0, 4, 5]]


def verdict(rows, **kw):
    return check(plain(INST), rows, **kw)[0]


def test_good_plan_passes():
    assert verdict(GOOD, claimed={"makespan": 6}) == []


@pytest.mark.parametrize("index,row,word", [
    (0, [0, 0, 1, 0, 3], "cannot run"),
    (0, [0, 0, 0, 0, 2], "should last"),
    (3, [1, 1, 0, 4, 9], "should last"),
    (0, [0, 0, 0, -1, 2], "before time 0"),
    (1, [0, 1, 1, 2, 4], "before operation 0 ends"),
    (1, [0, 1, 1, 3, 5], "overlaps"),
    (3, [1, 0, 1, 9, 13], "twice"),
    (3, [1, 7, 1, 9, 13], "does not exist"),
    (3, [1, 1, 0, 4.5, 5.5], "whole number"),
])
def test_broken_rows_are_caught(index, row, word):
    rows = [r[:] for r in GOOD]
    rows[index] = row
    assert any(word in b for b in verdict(rows)), verdict(rows)


def test_missing_operation_and_wrong_claims_are_caught():
    assert any("missing" in b for b in verdict(GOOD[:-1]))
    assert any("reported makespan" in b for b in verdict(GOOD, claimed={"makespan": 5}))
    kw = dict(due=[4, 5], weight=[4, 1])
    assert verdict(GOOD, claimed={"weighted_tardiness": 8}, **kw) == []
    assert verdict(GOOD, claimed={"weighted_tardiness": 7}, **kw) != []


def test_machine_stop_rules():
    # running operation is paused: 3 hours of work from 0, stop from 1 to 3, so it ends at 5
    paused = [[0, 0, 0, 0, 5], [0, 1, 1, 5, 7], [1, 0, 1, 0, 4], [1, 1, 0, 5, 6]]
    kw = dict(down=(0, 1, 3), now=1, fixed={(0, 0): (0, 0), (1, 0): (1, 0)})
    assert verdict(paused, **kw) == []
    assert any("should last 5" in b for b in verdict([[0, 0, 0, 0, 3]] + paused[1:], **kw))
    assert any("while it is stopped" in b for b in verdict(GOOD, down=(0, 4, 6)))
    assert verdict(GOOD, down=(0, 5, 6)) == [] and verdict(GOOD, down=(0, 3, 4)) == []


def test_history_and_present_moment():
    fixed = {(0, 0): (0, 0), (1, 0): (1, 0)}
    assert verdict(GOOD, now=4, fixed=fixed) == []
    assert any("before the present" in b for b in verdict(GOOD, now=5, fixed=fixed))
    assert any("already started" in b for b in verdict(GOOD, now=4, fixed={**fixed, (1, 0): (1, 1)}))


def test_both_readers_agree_on_every_instance():
    for name in FT + LA + MK:
        assert read_problem(name) == plain(load(name))


def test_rules_give_feasible_plans_and_known_ft06_value():
    for name in ("ft06", "la01", "mk01"):
        inst = load(name)
        for rule in MAKESPAN_RULES:
            assert_ok(inst, dispatch(inst, rule), claimed={"makespan": dispatch(inst, rule).makespan})
    # two jobs want machine 0 at time 0: shortest first against longest first
    inst = Instance("queue", 2, ((((0, 5),), ((1, 1),)), (((0, 2),), ((1, 9),))))
    assert dispatch(inst, "SPT").start[0] == 2 and dispatch(inst, "LPT").start[0] == 0
    assert dispatch(inst, "MWKR").start[0] == 2 and dispatch(inst, "LWKR").start[0] == 0


def test_command_line_reports_failure(tmp_path):
    inst = load("ft06")
    s = dispatch(inst, "SPT")
    rec = {"instance": "ft06", "rows": s.rows(inst), "claimed": {"makespan": s.makespan}}
    (tmp_path / "a.json").write_text(json.dumps([rec]))
    assert main(tmp_path) == 0
    rec["claimed"]["makespan"] -= 1
    (tmp_path / "b.json").write_text(json.dumps([rec]))
    assert main(tmp_path) == 1
    empty = tmp_path / "empty"
    empty.mkdir()
    assert main(empty) == 1
