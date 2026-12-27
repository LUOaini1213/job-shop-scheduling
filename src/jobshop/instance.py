"""Instances and schedules.

A job is a fixed sequence of operations. Each operation lists its possible machines as
(machine, processing time) pairs: one pair in the classic job shop, several in the flexible one.
Operations also have a flat number (0, 1, 2, ...) running through job 0, then job 1, and so on.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "data"

FT = ["ft06", "ft10", "ft20"]
LA = [f"la{i:02d}" for i in range(1, 41)]
MK = [f"mk{i:02d}" for i in range(1, 11)]
ORB = [f"orb{i:02d}" for i in range(1, 11)]     # used for tuning only, never for the reported results


@dataclass(frozen=True)
class Instance:
    name: str
    n_machines: int
    jobs: tuple                      # jobs[j][k] = ((machine, time), ...)
    offset: tuple = field(init=False)
    ops: tuple = field(init=False)   # ops[o] = ((machine, time), ...)
    job_of: tuple = field(init=False)
    pos_of: tuple = field(init=False)

    def __post_init__(self):
        offset, ops, job_of, pos_of = [], [], [], []
        for j, job in enumerate(self.jobs):
            offset.append(len(ops))
            for k, alts in enumerate(job):
                ops.append(alts)
                job_of.append(j)
                pos_of.append(k)
        for key, val in (("offset", offset), ("ops", ops), ("job_of", job_of), ("pos_of", pos_of)):
            object.__setattr__(self, key, tuple(val))

    @property
    def n_jobs(self):
        return len(self.jobs)

    @property
    def n_ops(self):
        return len(self.ops)

    @property
    def flexible(self):
        return any(len(a) > 1 for a in self.ops)

    def prev_op(self, o):
        return o - 1 if self.pos_of[o] > 0 else -1

    def next_op(self, o):
        return o + 1 if self.pos_of[o] + 1 < len(self.jobs[self.job_of[o]]) else -1

    def time_on(self, o, machine):
        for m, t in self.ops[o]:
            if m == machine:
                return t
        raise KeyError(f"operation {o} cannot run on machine {machine}")


def parse_or_library(text: str, name: str) -> Instance:
    """Read one instance out of OR-Library's jobshop1.txt."""
    m = re.search(rf"^\s*instance {re.escape(name)}\s*$", text, flags=re.M)
    if not m:
        raise KeyError(name)
    lines = [ln.split() for ln in text[m.end():].splitlines()]
    i = next(i for i, ln in enumerate(lines) if len(ln) == 2 and all(t.isdigit() for t in ln))
    n, mach = map(int, lines[i])
    jobs = []
    for ln in lines[i + 1:i + 1 + n]:
        v = list(map(int, ln))
        if len(v) != 2 * mach:
            raise ValueError(f"{name}: expected {2 * mach} numbers in a job line, found {len(v)}")
        jobs.append(tuple(((v[2 * k], v[2 * k + 1]),) for k in range(mach)))
    return Instance(name, mach, tuple(jobs))


def parse_flexible(text: str, name: str) -> Instance:
    """Read the flexible format: per job, the operation count, then per operation the number of
    machines followed by (machine, time) pairs; machines start at 0."""
    rows = [list(map(int, ln.split())) for ln in text.splitlines() if ln.strip()]
    n, mach = rows[0][:2]
    jobs = []
    for v in rows[1:1 + n]:
        i, ops = 1, []
        for _ in range(v[0]):
            c = v[i]
            ops.append(tuple((v[i + 1 + 2 * a], v[i + 2 + 2 * a]) for a in range(c)))
            i += 1 + 2 * c
        if i != len(v):
            raise ValueError(f"{name}: {len(v) - i} unread numbers in a job line")
        jobs.append(tuple(ops))
    return Instance(name, mach, tuple(jobs))


@lru_cache(maxsize=None)
def load(name: str) -> Instance:
    if name.startswith("mk"):
        return parse_flexible((DATA / "brandimarte" / f"{name}.txt").read_text(encoding="utf-8"), name)
    return parse_or_library((DATA / "or_library" / "jobshop1.txt").read_text(encoding="utf-8"), name)


@lru_cache(maxsize=None)
def published_bounds() -> dict:
    return json.loads((DATA / "published_bounds.json").read_text(encoding="utf-8"))


@dataclass
class Schedule:
    """start[o], machine[o] and dur[o] for every operation number o."""
    start: list
    machine: list
    dur: list

    @property
    def makespan(self):
        return max(s + d for s, d in zip(self.start, self.dur))

    def machine_sequences(self, n_machines):
        seq = [[] for _ in range(n_machines)]
        for o in sorted(range(len(self.start)), key=lambda o: (self.start[o], self.start[o] + self.dur[o])):
            seq[self.machine[o]].append(o)
        return seq

    def rows(self, inst: Instance):
        """Plain rows [job, operation, machine, start, end]: the only form the checker accepts."""
        return [[inst.job_of[o], inst.pos_of[o], self.machine[o], self.start[o], self.start[o] + self.dur[o]]
                for o in range(len(self.start))]


def job_completions(inst: Instance, sched: Schedule):
    out = [0] * inst.n_jobs
    for o in range(inst.n_ops):
        j = inst.job_of[o]
        out[j] = max(out[j], sched.start[o] + sched.dur[o])
    return out
