"""Heads, tails and critical paths.

Fix the order of operations on every machine. Then each operation waits for at most two others:
the previous operation of its job and the previous operation on its machine.

head[o]  the earliest moment o can start (longest chain of work before it)
tail[o]  the longest chain of work that must still follow after o has finished

head + duration + tail is the length of the longest chain through o. Operations for which this equals
the makespan are critical: delaying any of them delays the whole plan.
"""
from __future__ import annotations


def order_links(seqs, n):
    """Previous and next operation on the machine, -1 when there is none."""
    mp, ms = [-1] * n, [-1] * n
    for seq in seqs:
        for a, b in zip(seq, seq[1:]):
            ms[a] = b
            mp[b] = a
    return mp, ms


def heads(jp, js, mp, ms, dur, release=None):
    """Return (head, topological order); order is shorter than n if the machine orders form a cycle."""
    n = len(dur)
    head = list(release) if release else [0] * n
    wait = [(jp[o] >= 0) + (mp[o] >= 0) for o in range(n)]
    order = [o for o in range(n) if not wait[o]]
    for o in order:                         # the list grows while it is being read
        end = head[o] + dur[o]
        s = js[o]                           # next operation of the job
        if s >= 0:
            if end > head[s]:
                head[s] = end
            wait[s] -= 1
            if not wait[s]:
                order.append(s)
        s = ms[o]                           # next operation on the machine
        if s >= 0:
            if end > head[s]:
                head[s] = end
            wait[s] -= 1
            if not wait[s]:
                order.append(s)
    return head, order


def tails(js, ms, dur, order):
    tail = [0] * len(dur)
    for o in reversed(order):
        a, b = js[o], ms[o]
        ta = tail[a] + dur[a] if a >= 0 else 0
        tb = tail[b] + dur[b] if b >= 0 else 0
        tail[o] = ta if ta > tb else tb
    return tail


def critical_path(jp, mp, head, dur, last, pick=None):
    """Walk back from operation `last` along links without slack. Returns the path in time order.

    pick(a, b) chooses between the job link and the machine link when both have no slack."""
    path = [last]
    o = last
    while head[o] > 0:
        a, b = jp[o], mp[o]
        ok_a = a >= 0 and head[a] + dur[a] == head[o]
        ok_b = b >= 0 and head[b] + dur[b] == head[o]
        if ok_a and ok_b:
            o = pick(a, b) if pick else b
        elif ok_a:
            o = a
        elif ok_b:
            o = b
        else:
            break                           # starts at a release time, nothing binds before it
        path.append(o)
    path.reverse()
    return path


def blocks(path, machine):
    """Split a critical path into blocks: maximal runs of operations on the same machine."""
    out = []
    for o in path:
        if out and machine[out[-1][-1]] == machine[o]:
            out[-1].append(o)
        else:
            out.append([o])
    return out


def job_links(inst):
    n = inst.n_ops
    return [inst.prev_op(o) for o in range(n)], [inst.next_op(o) for o in range(n)]


def binding_chain(inst, sched, stop=None):
    """Critical path read from actual times: from the last operation back through whatever it waited for.

    stop = (machine, from, to). Returns (operations in time order, reason the chain begins where it does):
    "start" at time 0, "stop" when the first operation waited for the machine to come back, else "free"."""
    end = [s + d for s, d in zip(sched.start, sched.dur)]
    before = {}
    for seq in sched.machine_sequences(inst.n_machines):
        before.update({b: a for a, b in zip(seq, seq[1:])})
    o = max(range(inst.n_ops), key=lambda o: end[o])
    path = [o]
    while sched.start[o] > 0:
        waits = [p for p in (before.get(o, -1), inst.prev_op(o)) if p >= 0 and end[p] == sched.start[o]]
        if not waits:
            held = stop and sched.machine[o] == stop[0] and sched.start[o] == stop[2]
            return path[::-1], "stop" if held else "free"
        o = waits[0]
        path.append(o)
    return path[::-1], "start"
