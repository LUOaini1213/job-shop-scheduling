"""Stand-alone feasibility checker.

It shares no code with the solvers: it reads the raw data files with its own reader, takes a
schedule as plain rows [job, operation, machine, start, end], and recomputes every quantity.

    python src/jobshop/check.py results/schedules        (checks every stored schedule)
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

DATA = Path(__file__).resolve().parents[2] / "data"


def read_problem(name):
    """jobs[j][k] = {machine: time}, read straight from the raw file."""
    if name[:2] == "mk":
        words = (DATA / "brandimarte" / (name + ".txt")).read_text(encoding="utf-8").split()
        it = iter(words)
        n = int(next(it))
        next(it)                                            # machine count, not needed here
        jobs = []
        for _ in range(n):
            job = []
            for _ in range(int(next(it))):
                job.append({int(next(it)): int(next(it)) for _ in range(int(next(it)))})
            jobs.append(job)
        return jobs
    text = (DATA / "or_library" / "jobshop1.txt").read_text(encoding="utf-8")
    tail = text.split("instance " + name + "\n", 1)[1].split("+++\n", 2)[1]
    body = tail.split("\n")[1:]                             # drop the description line
    n = int(body[0].split()[0])
    jobs = []
    for line in body[1:1 + n]:
        v = [int(w) for w in line.split()]
        jobs.append([{m: t} for m, t in zip(v[::2], v[1::2])])
    return jobs


def check(jobs, rows, *, down=None, now=0, fixed=None, claimed=None, due=None, weight=None):
    """Return (list of violations, recomputed values).

    down    (machine, from, to): the machine cannot work in [from, to). An operation already running
            at `from` is paused and finishes later by the length of the stop.
    now     operations that are not in `fixed` may not start before this moment.
    fixed   {(job, operation): (machine, start)} for work that had already started.
    claimed {"makespan": .., "weighted_tardiness": ..}: values the solver reported.
    """
    bad = []
    seen = {}
    fixed = fixed or {}
    for row in rows:
        j, k, m, s, e = row
        if (j, k) in seen:
            bad.append(f"job {j} operation {k} appears twice")
        seen[j, k] = (m, s, e)
        if not (0 <= j < len(jobs) and 0 <= k < len(jobs[j])):
            bad.append(f"job {j} operation {k} does not exist")
            continue
        if any(isinstance(v, bool) or not isinstance(v, int) for v in row):
            bad.append(f"job {j} operation {k} has a value that is not a whole number")
        if s < 0:
            bad.append(f"job {j} operation {k} starts before time 0")
        if m not in jobs[j][k]:
            bad.append(f"job {j} operation {k} cannot run on machine {m}")
            continue
        need = jobs[j][k][m]
        if down and m == down[0]:
            a, b = down[1], down[2]
            if s < a < s + need:
                need += b - a
            elif s < b and s + need > a:
                bad.append(f"job {j} operation {k} runs on machine {m} while it is stopped")
        if e - s != need:
            bad.append(f"job {j} operation {k} lasts {e - s}, should last {need}")
        if (j, k) in fixed:
            if fixed[j, k] != (m, s):
                bad.append(f"job {j} operation {k} had already started and was changed")
        elif s < now:
            bad.append(f"job {j} operation {k} is newly planned before the present moment")
    for j, job in enumerate(jobs):
        for k in range(len(job)):
            if (j, k) not in seen:
                bad.append(f"job {j} operation {k} is missing")
            elif k and (j, k - 1) in seen and seen[j, k][1] < seen[j, k - 1][2]:
                bad.append(f"job {j} operation {k} starts before operation {k - 1} ends")
    by_machine = {}
    for (j, k), (m, s, e) in seen.items():
        by_machine.setdefault(m, []).append((s, e, j, k))
    for m, items in by_machine.items():
        items.sort()
        for (s1, e1, j1, k1), (s2, e2, j2, k2) in zip(items, items[1:]):
            if s2 < e1:
                bad.append(f"machine {m}: job {j1} operation {k1} overlaps job {j2} operation {k2}")
    values = {"makespan": max((e for _, _, e in seen.values()), default=0)}
    if due is not None:
        last = {}
        for (j, _), (_, _, e) in seen.items():
            last[j] = max(last.get(j, 0), e)
        values["weighted_tardiness"] = sum(weight[j] * max(0, c - due[j]) for j, c in last.items())
    for key, val in (claimed or {}).items():
        if values.get(key) != val:
            bad.append(f"reported {key} is {val}, recomputed {values.get(key)}")
    return bad, values


def check_record(rec):
    """Check one stored schedule record (see results/schedules/*.json)."""
    jobs = read_problem(rec["instance"])
    if rec.get("rush_job") is not None:                     # a rush order repeats an existing job
        jobs = jobs + [jobs[rec["rush_job"]]]
    fixed = {(j, k): (m, s) for j, k, m, s in rec.get("fixed", [])}
    bad, _ = check(jobs, rec["rows"], down=rec.get("down"), now=rec.get("now", 0), fixed=fixed,
                   claimed=rec["claimed"], due=rec.get("due"), weight=rec.get("weight"))
    return bad


def main(folder):
    files = sorted(Path(folder).glob("*.json"))
    total = failed = 0
    for path in files:
        for rec in json.loads(path.read_text(encoding="utf-8")):
            bad = check_record(rec)
            total += 1
            if bad:
                failed += 1
                print(f"{path.name} {rec['instance']} {rec.get('label', '')}: {bad[:3]}")
    print(f"checked {total} schedules in {len(files)} files, {failed} with violations")
    return 1 if failed or not total else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1]))
