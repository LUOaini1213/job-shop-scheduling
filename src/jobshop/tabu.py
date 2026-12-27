"""Tabu search.

Why only critical operations are moved
  The makespan is the length of the critical path. A move that leaves every link of that path in
  place also leaves its length in place, so the plan cannot get shorter. Inside a run of
  operations on one machine (a block), swapping two middle operations does not help either: the
  block still starts and ends with the same operations and still takes the same time in total.
  Only the edges of a block matter.

N5 swaps the first two and the last two operations of each block (not the first two of the first
block, not the last two of the last block: that cannot shorten the path).
N7 also moves an operation from inside a block to either end, and either end into the inside.

Tabu list: after a before b was turned into b before a, putting a before b again is forbidden for a
while, so the search can leave a local optimum instead of undoing its last step. A forbidden move is
still allowed if its estimate beats the best plan so far.
"""
from __future__ import annotations

import random

from .graph import blocks, critical_path, heads, job_links, order_links, tails
from .instance import Instance, Schedule
from .rules import best_rule


def n5_moves(blks):
    """(a, b, passed) means: move a to just after b; passed are the operations it jumps over."""
    out = []
    for i, blk in enumerate(blks):
        if len(blk) < 2:
            continue
        if i > 0:
            out.append(("after", blk[0], blk[1:2]))
        if i < len(blks) - 1 and (len(blk) > 2 or i == 0):
            out.append(("after", blk[-2], blk[-1:]))
    return out


def n7_moves(blks, head, tail, dur, jp, js):
    """N5 plus longer moves inside a block. The two tests are the usual sufficient conditions for
    the new order to be free of cycles."""
    out = []
    for i, blk in enumerate(blks):
        k = len(blk)
        if k < 2:
            continue
        first, last = i > 0, i < len(blks) - 1
        spans = set()
        for x in range(k):
            if first and x > 0:
                spans.add((0, x))
            if last and x < k - 1:
                spans.add((x, k - 1))
        for a, b in spans:
            u, v = blk[a], blk[b]
            after_u = js[u]
            if b == a + 1 or after_u < 0 or tail[v] + dur[v] >= tail[after_u] + dur[after_u]:
                out.append(("after", u, blk[a + 1:b + 1]))
            before_v = jp[v]
            if b > a + 1 and (before_v < 0 or head[u] + dur[u] >= head[before_v] + dur[before_v]):
                out.append(("before", v, blk[a:b]))
    return out


def estimate(move, head, tail, dur, jp, js, mp, ms):
    """Length of the longest chain through the moved operations, from old heads and tails.
    Much cheaper than recomputing the whole plan; exact for most swaps, a close guess for longer moves."""
    kind, x, passed = move
    seq = passed + [x] if kind == "after" else [x] + passed
    left = mp[x] if kind == "after" else mp[passed[0]]
    right = ms[passed[-1]] if kind == "after" else ms[x]
    end = head[left] + dur[left] if left >= 0 else 0
    h = []
    for o in seq:
        j = jp[o]
        r = head[j] + dur[j] if j >= 0 else 0
        if end > r:
            r = end
        h.append(r)
        end = r + dur[o]
    best = 0
    q = tail[right] + dur[right] if right >= 0 else 0
    for i in range(len(seq) - 1, -1, -1):
        o = seq[i]
        j = js[o]
        t = tail[j] + dur[j] if j >= 0 else 0
        if q > t:
            t = q
        total = h[i] + dur[o] + t
        if total > best:
            best = total
        q = t + dur[o]
    return best


def apply_move(seq, move):
    kind, x, passed = move
    i = seq.index(x)
    if kind == "after":
        k = len(passed)
        seq[i:i + k + 1] = passed + [x]
    else:
        k = len(passed)
        seq[i - k:i + 1] = [x] + passed


def new_orders(move):
    """Order pairs (first, second) that the move creates."""
    kind, x, passed = move
    return [(p, x) for p in passed] if kind == "after" else [(x, p) for p in passed]


def old_orders(move):
    return [(b, a) for a, b in new_orders(move)]


def safe_pairs(seqs, head, dur, js):
    """Neighbouring pairs (a, b) on a machine, critical or not, that can change places without a cycle.

    Swapping closes a cycle only if b also waits for a through a's next operation in its job. If that
    operation ends after b starts, b cannot be waiting for it. Every critical pair passes this test."""
    out = []
    for seq in seqs:
        for a, b in zip(seq, seq[1:]):
            nxt = js[a]
            if nxt < 0 or head[nxt] + dur[nxt] > head[b]:
                out.append((a, b))
    return out


def tabu_jobshop(inst: Instance, *, seed=0, iterations=20000, neighbourhood="N7", tenure=12, stall=2000,
                 start: Schedule | None = None, any_swap=None, target=None) -> dict:
    """Minimise the makespan of a classic job shop.

    stall     after this many steps without a new best plan, go back to the best plan and shake it
    any_swap  control experiment: candidates are 8 random neighbouring pairs, critical or not.
              "estimate" compares them by the same estimate as the real search. That estimate only covers the
              chain through the moved pair, so it flatters pairs off the critical path; "exact" compares
              the recomputed makespans instead.
    target    stop early once this value is reached (a proven lower bound)
    """
    rng = random.Random(f"{inst.name}-{seed}")
    n = inst.n_ops
    if start is None:
        start = best_rule(inst)[1]
    dur, machine = start.dur, start.machine
    jp, js = job_links(inst)
    last = [o for o in range(n) if js[o] < 0]        # the plan ends with the last operation of some job
    seqs = start.machine_sequences(inst.n_machines)
    best_seqs, best = [s[:] for s in seqs], start.makespan
    tabu, last_gain, best_iter = {}, 0, 0
    evaluated = 0
    it = 0
    mp, ms = order_links(seqs, n)
    head, order = heads(jp, js, mp, ms, dur)
    cmax = max([head[o] + dur[o] for o in last])
    for it in range(1, iterations + 1):
        tail = tails(js, ms, dur, order)
        if any_swap:
            pairs = safe_pairs(seqs, head, dur, js)
            moves = [("after", a, [b]) for a, b in rng.sample(pairs, min(8, len(pairs)))]
        else:
            ends = [o for o in last if head[o] + dur[o] == cmax]
            path = critical_path(jp, mp, head, dur, rng.choice(ends), lambda a, b: a if rng.random() < 0.5 else b)
            blks = blocks(path, machine)
            moves = n5_moves(blks) if neighbourhood == "N5" else n7_moves(blks, head, tail, dur, jp, js)
        if not moves:
            break                                    # one block or one job explains the makespan: optimal
        evaluated += len(moves)
        choice, choice_val, ties = None, None, 0
        for mv in moves:
            if any_swap == "exact":
                a, b = mv[1], mv[2][0]
                swap_links(mp, ms, a, b)
                new_head, _ = heads(jp, js, mp, ms, dur)
                swap_links(mp, ms, b, a)
                val = max([new_head[o] + dur[o] for o in last])
            else:
                val = estimate(mv, head, tail, dur, jp, js, mp, ms)
            if val >= best and any(tabu.get(pair, 0) >= it for pair in new_orders(mv)):
                continue
            if choice is None or val < choice_val:
                choice, choice_val, ties = mv, val, 1
            elif val == choice_val:
                ties += 1
                if rng.random() * ties < 1:
                    choice = mv
        if choice is None:
            choice = rng.choice(moves)
        seq = seqs[machine[choice[1]]]
        backup = seq[:]
        apply_move(seq, choice)
        mp, ms = order_links(seqs, n)
        head, order = heads(jp, js, mp, ms, dur)
        if len(order) < n:                           # the order formed a cycle: undo
            seq[:] = backup
            mp, ms = order_links(seqs, n)
            head, order = heads(jp, js, mp, ms, dur)
        until = it + tenure + rng.randrange(tenure // 2 + 1)
        for pair in old_orders(choice):
            tabu[pair] = until
        cmax = max([head[o] + dur[o] for o in last])
        if cmax < best:
            best, best_seqs, best_iter, last_gain = cmax, [s[:] for s in seqs], it, it
            if target is not None and best <= target:
                break
        elif it - last_gain >= stall:
            seqs = [s[:] for s in best_seqs]
            tabu.clear()
            last_gain = it
            for _ in range(rng.randint(3, 10)):      # shake: random critical swaps keep the plan feasible
                mp, ms = order_links(seqs, n)
                head, order = heads(jp, js, mp, ms, dur)
                top = max(head[o] + dur[o] for o in last)
                path = critical_path(jp, mp, head, dur,
                                     rng.choice([o for o in last if head[o] + dur[o] == top]),
                                     lambda a, b: a if rng.random() < 0.5 else b)
                swaps = [("after", b[i], [b[i + 1]]) for b in blocks(path, machine) for i in range(len(b) - 1)]
                if not swaps:
                    break
                mv = rng.choice(swaps)
                apply_move(seqs[machine[mv[1]]], mv)
            mp, ms = order_links(seqs, n)
            head, order = heads(jp, js, mp, ms, dur)
            cmax = max([head[o] + dur[o] for o in last])
    mp, ms = order_links(best_seqs, n)
    head, _ = heads(jp, js, mp, ms, dur)
    return {"schedule": Schedule(head, list(machine), list(dur)), "value": best, "iterations": it,
            "best_iteration": best_iter, "evaluated": evaluated}


def simple_lower_bound(inst: Instance) -> int:
    """No plan can be shorter than the longest job, nor than the work waiting for the busiest machine."""
    pmin = [min(t for _, t in alts) for alts in inst.ops]
    bound = max(sum(pmin[inst.offset[j]:inst.offset[j] + len(job)]) for j, job in enumerate(inst.jobs))
    if inst.flexible:
        return max(bound, -(-sum(pmin) // inst.n_machines))
    before = [sum(pmin[inst.offset[inst.job_of[o]]:o]) for o in range(inst.n_ops)]
    after = [sum(pmin[o + 1:inst.offset[inst.job_of[o]] + len(inst.jobs[inst.job_of[o]])]) for o in range(inst.n_ops)]
    for mach in range(inst.n_machines):
        mine = [o for o in range(inst.n_ops) if inst.ops[o][0][0] == mach]
        if mine:
            bound = max(bound, min(before[o] for o in mine) + sum(pmin[o] for o in mine) + min(after[o] for o in mine))
    return bound


def insertions(inst, o, seqs, machine, dur, jp, js, mp, ms):
    """All safe ways to take operation o out and put it back, on any machine that can do it.

    Without o the plan has heads r and tails q. Put between x and z on a machine, o starts at
    max(r[o], r[x] + dur[x]) and is followed by max(q[o], q[z] + dur[z]) of work, so the longest chain
    through o is known exactly. Only places after everything that must come early and before everything
    that must come late are offered; those can never form a cycle."""
    a, b, d = mp[o], ms[o], dur[o]
    if a >= 0:
        ms[a] = b
    if b >= 0:
        mp[b] = a
    mp[o] = ms[o] = -1
    dur[o] = 0
    r, order = heads(jp, js, mp, ms, dur)
    q = tails(js, ms, dur, order)
    rest = max([r[x] + d for x, d in enumerate(dur)])
    ro, qo = r[o], q[o]
    out = []
    for mach, p in inst.ops[o]:
        seq = [x for x in seqs[mach] if x != o]
        lo, hi = 0, len(seq)
        for i, x in enumerate(seq):
            late, early = r[x] + dur[x] > ro, q[x] + dur[x] > qo
            if early and not late:
                lo = i + 1
            if late and not early:
                hi = i
                break
        here = seqs[mach].index(o) if mach == machine[o] else -1
        for i in range(lo, hi + 1):
            if i == here:
                continue
            begin = max(ro, r[seq[i - 1]] + dur[seq[i - 1]]) if i > 0 else ro
            follow = max(qo, q[seq[i]] + dur[seq[i]]) if i < len(seq) else qo
            out.append((max(rest, begin + p + follow), begin + p + follow, o, mach, i, p))
    dur[o] = d
    mp[o], ms[o] = a, b
    if a >= 0:
        ms[a] = o
    if b >= 0:
        mp[b] = o
    return out


def tabu_flexible(inst: Instance, *, seed=0, iterations=2000, tenure=12, stall=400,
                  start: Schedule | None = None, target=None) -> dict:
    """Minimise the makespan when operations may choose their machine: every move takes one critical
    operation out of the plan and puts it back in a better place, possibly on another machine."""
    rng = random.Random(f"{inst.name}-{seed}")
    n = inst.n_ops
    if start is None:
        start = best_rule(inst)[1]
    machine, dur = list(start.machine), list(start.dur)
    seqs = start.machine_sequences(inst.n_machines)
    jp, js = job_links(inst)
    state = lambda: ([s[:] for s in seqs], machine[:], dur[:])
    best, best_state, best_iter, last_gain = start.makespan, state(), 0, 0
    tabu = {}
    it = evaluated = 0
    for it in range(1, iterations + 1):
        mp, ms = order_links(seqs, n)
        head, _ = heads(jp, js, mp, ms, dur)
        cmax = max(head[o] + dur[o] for o in range(n))
        ends = [o for o in range(n) if head[o] + dur[o] == cmax]
        path = critical_path(jp, mp, head, dur, rng.choice(ends), lambda a, b: a if rng.random() < 0.5 else b)
        cands = [c for o in path for c in insertions(inst, o, seqs, machine, dur, jp, js, mp, ms)]
        if not cands:
            break
        evaluated += len(cands)
        shaking = it - last_gain > stall
        if shaking:                                  # go back to the best plan, then take random moves
            (seqs, machine, dur) = ([s[:] for s in best_state[0]], best_state[1][:], best_state[2][:])
            tabu.clear()
            last_gain = it
            for _ in range(rng.randint(3, 10)):
                mp, ms = order_links(seqs, n)
                head, _ = heads(jp, js, mp, ms, dur)
                top = max(range(n), key=lambda o: head[o] + dur[o])
                path = critical_path(jp, mp, head, dur, top, lambda a, b: a if rng.random() < 0.5 else b)
                opts = insertions(inst, rng.choice(path), seqs, machine, dur, jp, js, mp, ms)
                if opts:
                    _place(seqs, machine, dur, rng.choice(opts))
            continue
        ok = [c for c in cands if c[0] < best or tabu.get((c[2], c[3]), 0) < it]
        if ok:
            low = min(c[:2] for c in ok)
            move = rng.choice([c for c in ok if c[:2] == low])
        else:
            move = rng.choice(cands)
        tabu[move[2], machine[move[2]]] = it + tenure + rng.randrange(tenure // 2 + 1)
        _place(seqs, machine, dur, move)
        if move[0] < best:
            best, best_state, best_iter, last_gain = move[0], state(), it, it
            if target is not None and best <= target:
                break
    seqs, machine, dur = best_state
    mp, ms = order_links(seqs, n)
    head, _ = heads(jp, js, mp, ms, dur)
    return {"schedule": Schedule(head, machine, dur), "value": best, "iterations": it,
            "best_iteration": best_iter, "evaluated": evaluated}


def _place(seqs, machine, dur, move):
    _, _, o, mach, i, p = move
    seqs[machine[o]].remove(o)
    seqs[mach].insert(i, o)
    machine[o], dur[o] = mach, p


def tabu_makespan(inst: Instance, *, seed=0, iterations=None, target=None, **kw) -> dict:
    fn = tabu_flexible if inst.flexible else tabu_jobshop
    if iterations is not None:
        kw["iterations"] = iterations
    return fn(inst, seed=seed, target=target, **kw)


def swap_links(mp, ms, a, b):
    """Turn "... a b ..." into "... b a ..." on their machine."""
    p, s = mp[a], ms[b]
    if p >= 0:
        ms[p] = b
    if s >= 0:
        mp[s] = a
    mp[b], ms[b], mp[a], ms[a] = p, a, b, s


def tabu_tardiness(inst: Instance, due, weight, start: Schedule, *, seed=0, iterations=8000, tenure=12,
                   stall=1500) -> dict:
    """Minimise weighted tardiness in a classic job shop.

    Every late job has its own critical path: the chain of work that fixes its finish. Candidates are
    all neighbouring pairs on one machine along those paths. Each candidate is evaluated exactly."""
    rng = random.Random(f"{inst.name}-{seed}")
    n = inst.n_ops
    dur, machine = start.dur, start.machine
    jp, js = job_links(inst)
    last = [inst.offset[j] + len(job) - 1 for j, job in enumerate(inst.jobs)]
    mp, ms = order_links(start.machine_sequences(inst.n_machines), n)

    def cost(head):
        return sum(w * max(0, head[o] + dur[o] - d) for o, d, w in zip(last, due, weight))

    head, _ = heads(jp, js, mp, ms, dur)
    cur = best = cost(head)
    best_links, best_iter, last_gain = (mp[:], ms[:]), 0, 0
    tabu = {}
    it = evaluated = 0
    coin = lambda a, b: a if rng.random() < 0.5 else b

    def swaps(head):
        found = {}
        for o, d in zip(last, due):
            if head[o] + dur[o] > d:
                path = critical_path(jp, mp, head, dur, o, coin)
                for a, b in zip(path, path[1:]):
                    if ms[a] == b and jp[b] != a:
                        found[a, b] = True
        return list(found)

    for it in range(1, iterations + 1):
        if best == 0:
            it -= 1
            break
        cands = swaps(head)
        if not cands:
            break
        evaluated += len(cands)
        choice, val, ties = None, None, 0
        for a, b in cands:
            swap_links(mp, ms, a, b)
            c = cost(heads(jp, js, mp, ms, dur)[0])
            swap_links(mp, ms, b, a)
            if c >= best and tabu.get((b, a), 0) >= it:
                continue
            if choice is None or c < val:
                choice, val, ties = (a, b), c, 1
            elif c == val:
                ties += 1
                if rng.random() * ties < 1:
                    choice = (a, b)
        a, b = choice if choice else rng.choice(cands)
        swap_links(mp, ms, a, b)
        tabu[a, b] = it + tenure + rng.randrange(tenure // 2 + 1)
        head, _ = heads(jp, js, mp, ms, dur)
        cur = cost(head)
        if cur < best:
            best, best_links, best_iter, last_gain = cur, (mp[:], ms[:]), it, it
        elif it - last_gain >= stall:
            mp, ms = best_links[0][:], best_links[1][:]
            tabu.clear()
            last_gain = it
            head, _ = heads(jp, js, mp, ms, dur)
            for _ in range(rng.randint(3, 10)):
                cands = swaps(head)
                if not cands:
                    break
                swap_links(mp, ms, *rng.choice(cands))
                head, _ = heads(jp, js, mp, ms, dur)
    head, _ = heads(jp, js, *best_links, dur)
    return {"schedule": Schedule(head, list(machine), list(dur)), "value": best, "iterations": it,
            "best_iteration": best_iter, "evaluated": evaluated}
