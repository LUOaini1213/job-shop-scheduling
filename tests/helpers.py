import itertools
import random
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from jobshop.check import check                                             # noqa: E402
from jobshop.instance import Instance                                       # noqa: E402


def plain(inst):
    """The instance in the checker's own format."""
    return [[dict(alts) for alts in job] for job in inst.jobs]


def assert_ok(inst, sched, **kw):
    bad, values = check(plain(inst), sched.rows(inst), **kw)
    assert bad == []
    return values


def tiny(seed, jobs=3, machines=3, flexible=False):
    rng = random.Random(seed)
    out = []
    for _ in range(jobs):
        route = rng.sample(range(machines), machines)
        job = []
        for m in route:
            alts = {m: rng.randint(1, 9)}
            if flexible and rng.random() < 0.7:
                alts[(m + rng.randint(1, machines - 1)) % machines] = rng.randint(1, 9)
            job.append(tuple(sorted(alts.items())))
        out.append(tuple(job))
    return Instance(f"tiny{seed}", machines, tuple(out))


def enumerate_best(inst, due=None, weight=None, release=None, fixed=None, longer=None):
    """True optimum by trying every machine choice and every order on every machine.

    Written on its own: start times come from repeated relaxation, not from the package's graph code.
    release {(j, k): earliest start}, fixed {(j, k): start}, longer {(j, k): extra time} describe a plan
    that is already under way."""
    release, fixed, longer = release or {}, fixed or {}, longer or {}
    jobs = plain(inst)
    ops = [(j, k) for j, job in enumerate(jobs) for k in range(len(job))]
    best = None
    for choice in itertools.product(*[sorted(jobs[j][k].items()) for j, k in ops]):
        where = dict(zip(ops, choice))
        groups = {}
        for op in ops:
            groups.setdefault(where[op][0], []).append(op)
        for perms in itertools.product(*[itertools.permutations(g) for g in groups.values()]):
            links = [((j, k - 1), (j, k)) for j, k in ops if k]
            links += [(a, b) for p in perms for a, b in zip(p, p[1:])]
            start = {op: fixed.get(op, release.get(op, 0)) for op in ops}
            for _ in range(len(ops) + 1):
                changed = False
                for a, b in links:
                    t = start[a] + where[a][1] + longer.get(a, 0)
                    if t > start[b]:
                        start[b] = t
                        changed = True
                if not changed:
                    break
            else:
                continue                                    # orders contradict each other
            if any(start[op] != t for op, t in fixed.items()):
                continue                                    # would have to change the past
            end = [max(start[j, k] + where[j, k][1] + longer.get((j, k), 0) for k in range(len(job))) for j, job in enumerate(jobs)]
            val = max(end) if due is None else sum(w * max(0, e - d) for e, d, w in zip(end, due, weight))
            if best is None or val < best:
                best = val
    return best
