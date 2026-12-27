"""Break the code on purpose, one place at a time, and check that the tests notice.

    python scripts/mutation_test.py        writes results/mutation.json
Works on a temporary copy; the repository itself is never touched.
"""
from __future__ import annotations

import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from common import RESULTS, ROOT, save_json

CH, GR, RU, MI, CP, TA, TW, RE, IN = (f"src/jobshop/{n}.py" for n in (
    "check", "graph", "rules", "mip", "cp", "tabu", "tardiness", "reschedule", "instance"))

MUTANTS = [
    (CH, "seen[j, k][1] < seen[j, k - 1][2]", "seen[j, k][1] < seen[j, k - 1][1]", "checker: job order compared with the start"),
    (CH, "            if s2 < e1:", "            if s2 < s1:", "checker: overlap on a machine tolerated"),
    (CH, "        if e - s != need:", "        if e - s < need:", "checker: operations may take too long"),
    (CH, "        if m not in jobs[j][k]:", "        if False:", "checker: any machine accepted"),
    (CH, "need += b - a", "need += 0", "checker: a paused operation loses the stop"),
    (CH, "elif s < b and s + need > a:", "elif s < b and s + need > b:", "checker: work during a stop tolerated"),
    (CH, "        elif s < now:", "        elif s < 0:", "checker: new work may be planned in the past"),
    (CH, "if values.get(key) != val:", "if False:", "checker: reported values not compared"),
    (GR, "            if end > head[s]:\n                head[s] = end\n            wait[s] -= 1\n            if not wait[s]:\n                order.append(s)\n        s = ms[o]",
     "            if end < head[s]:\n                head[s] = end\n            wait[s] -= 1\n            if not wait[s]:\n                order.append(s)\n        s = ms[o]",
     "heads: job link ignored"),
    (GR, "tail[o] = ta if ta > tb else tb", "tail[o] = tb if ta > tb else ta", "tails: shorter chain kept"),
    (GR, "ok_b = b >= 0 and head[b] + dur[b] == head[o]", "ok_b = b >= 0", "critical path walks over gaps"),
    (RU, "            return -remaining[j]", "            return remaining[j]", "MWKR picks the least work"),
    (RU, "end, m, p = min((max(ready[j], free[m]) + p, m, p)", "end, m, p = max((max(ready[j], free[m]) + p, m, p)",
     "rules send work to the slowest machine"),
    (MI, "terms.append((y, -big))", "terms.append((y, -big)); rhs -= 1", "MIP: one row one unit too strict"),
    (MI, "big = latest_end[u] - pmin[u] + pu - head[v] if tight else total", "big = (latest_end[u] - pmin[u] + pu - head[v]) // 2 if tight else total",
     "MIP: big M too small"),
    (MI, "- head[v] if tight else total", "if tight else total", "MIP: big M larger than needed"),
    (MI, "row(terms + [(c, -1)], -inf, -(fixed + first + rest))", "row(terms + [(c, -1)], -inf, -(fixed + first + rest) - 3)",
     "MIP: machine load bound too high"),
    (MI, "row([(m.x[o, mach], 1) for mach, _ in inst.ops[o]], 1, 1)", "row([(m.x[o, mach], 1) for mach, _ in inst.ops[o]], 0, 1)",
     "MIP: an operation may skip its machine"),
    (MI, "ub // weight[j])", "ub // weight[j] // 4)", "MIP: jobs forced to end too early"),
    (CP, "            model.add(start[o + 1] >= end[o])", "            model.add(start[o + 1] >= start[o])", "CP: job order ignored"),
    (CP, "    for items in on:\n        model.add_no_overlap(items)", "    for items in on[1:]:\n        model.add_no_overlap(items)",
     "CP: first machine may overlap"),
    (CP, "terms.append(weight[j] * late)", "terms.append(late)", "CP: job weights ignored"),
    (CP, "terms.append(change_cost * (1 - same))", "terms.append(change_cost * same)", "CP: changes rewarded"),
    (CP, "            on[down[0]].append(", "            on[down[0] - 1].append(", "CP: the wrong machine stops"),
    (TA, "        if i > 0:\n            out.append((\"after\", blk[0], blk[1:2]))", "        if i >= 0:\n            out.append((\"after\", blk[0], blk[1:2]))",
     "N5: start of the first block swapped too"),
    (TA, "if val >= best and any(tabu.get(pair, 0) >= it for pair in new_orders(mv)):", "if any(True for pair in new_orders(mv)):",
     "tabu: every move forbidden"),
    (TA, "        if cmax < best:", "        if cmax > best:", "tabu: the worst plan is kept"),
    (TA, "        if end > r:\n            r = end", "        if end < r:\n            r = end", "estimate ignores the machine queue"),
    (TA, "            if early and not late:\n                lo = i + 1", "            if early and not late:\n                lo = 0", "insertion may form a cycle"),
    (TA, "rest = max([r[x] + d for x, d in enumerate(dur)])", "rest = 0", "insertion value ignores the rest of the plan"),
    (TA, "            if c >= best and tabu.get((b, a), 0) >= it:", "            if tabu.get((b, a), 0) >= 0:", "tardiness tabu: every move forbidden"),
    (TA, "head[nxt] + dur[nxt] > head[b]", "head[nxt] + dur[nxt] <= head[b]", "control experiment: test for cycles turned round"),
    (TA, "            if any_swap == \"exact\":", "            if False:", "control experiment: exact comparison switched off"),
    (RU, "return -left - 1e-6 * remaining[j]", "return left - 1e-6 * remaining[j]", "MOPNR picks the fewest operations"),
    (RU, "            return p - remaining[j]", "            return -p - remaining[j]", "LRM counts the operation itself twice"),
    (RU, "            return p / remaining[j]", "            return p / total[j]", "SPT/TWKR divides by the total work"),
    (RU, "limit = begin + 1 ", "limit = begin + 9 ", "queue build lets a machine wait"),
    (RU, "limit, _, m = min((t + p, t, m) for t, p, m in options)", "limit, _, m = max((t + p, t, m) for t, p, m in options)",
     "active build looks at the latest finish"),
    (RU, "        free[m], ready[j] = max(free[m], s + d), max(ready[j], s + d)", "        free[m], ready[j] = free[m], max(ready[j], s + d)",
     "rules forget that a machine is still busy with past work"),
    (RU, "        free[down[0]] = max(free[down[0]], down[2])", "        pass", "rules ignore the stopped machine"),
    (RU, "return (due[j] - t - remaining[j]) / left", "return (due[j] - t - remaining[j]) * left", "S/OPN multiplies the slack"),
    (RU, "return max(due[j], t + remaining[j])", "return min(due[j], t + remaining[j])", "MDD takes the smaller date"),
    (CP, "                    model.add_implication(same, pick[o, mach])", "                    pass", "CP: a new machine costs nothing"),
    (RE, "len(restarted | moved)", "len(restarted)", "a new machine is not counted as a change"),
    (RE, "                    if s - t >= p:", "                    if s - t >= 0:", "rush order squeezed into gaps that are too short"),
    (RE, "    return compact(inst, Schedule(list(base.start), machine, dur), past, event)", "    return shift_only(inst, base, event)",
     "keep order: open work is never moved earlier"),
    (TW, "return [int(f * sum(", "return [round(f * sum(", "due dates rounded instead of cut"),
    (TW, "return [4 if j < a else 2 if j < b else 1", "return [1 if j < a else 2 if j < b else 4", "job weights reversed"),
    (RE, "        if base.start[o] < event.now:", "        if base.start[o] <= event.now:", "work about to start counts as history"),
    (RE, "                d += event.length", "                d += 0", "re-planning: the paused operation is not extended"),
    (RE, "    machine, dur, release = list(base.machine), list(base.dur), list(base.start)",
     "    machine, dur, release = list(base.machine), list(base.dur), [event.now if s >= event.now else s for s in base.start]",
     "shift only: work may start earlier than planned"),
    (RE, "if sched.start[x] < ready or x in past)", "if x in past)", "rush order pushes in front of running work"),
    (RE, "!= (new.start[a] < new.start[b]):", "== (new.start[a] < new.start[b]):", "order changes counted the wrong way round"),
    (RE, "    elif price == 0:", "    elif False:", "free policy keeps idle time"),
    (IN, "jobs.append(tuple(((v[2 * k], v[2 * k + 1]),) for k in range(mach)))", "jobs.append(tuple(((v[2 * k], v[2 * k + 1]),) for k in reversed(range(mach))))",
     "reader: jobs run backwards"),
]


def tests_pass(work: Path) -> bool:
    cmd = [sys.executable, "-B", "-m", "pytest", "-x", "-q", "--deselect", "tests/test_repo.py"]
    code = subprocess.run(cmd, cwd=work, capture_output=True, timeout=300).returncode
    if code not in (0, 1):                                  # 1 means tests failed; anything else is a broken run
        raise RuntimeError(f"pytest stopped with code {code}")
    return code == 0


def main() -> int:
    only = [int(a) for a in sys.argv[1:]]                       # numbers of single changes, for trying them out
    rows = []
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        work = Path(tmp) / "repo"
        shutil.copytree(ROOT, work, ignore=shutil.ignore_patterns(".git", "local", "results", "__pycache__", "docs"))
        if not only and not tests_pass(work):
            print("the unchanged code does not pass its tests")
            return 2
        for i, (rel, old, new, what) in enumerate(MUTANTS, 1):
            if only and i not in only:
                continue
            path = work / rel
            src = path.read_text(encoding="utf-8")
            if src.count(old) != 1:
                print(f"{i}: pattern found {src.count(old)} times in {rel}: {what}")
                return 2
            path.write_text(src.replace(old, new), encoding="utf-8", newline="\n")
            try:
                caught = not tests_pass(work)
            except subprocess.TimeoutExpired:
                caught = True
            path.write_text(src, encoding="utf-8", newline="\n")
            rows.append({"file": rel, "change": what, "caught": caught})
            print(f"{i:2d} {'caught' if caught else 'MISSED'}  {what}", flush=True)
        if not tests_pass(work):
            print("the restored copy fails, the run is not valid")
            return 2
    if only:
        return 0
    save_json(RESULTS / "mutation.json", {"total": len(rows), "caught": sum(r["caught"] for r in rows), "changes": rows})
    print(f"caught {sum(r['caught'] for r in rows)} of {len(rows)}")
    return 0 if all(r["caught"] for r in rows) else 1


if __name__ == "__main__":
    sys.exit(main())
