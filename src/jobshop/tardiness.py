"""Weighted tardiness: every job has a due date and a weight, and pays weight * hours late.

Due dates and weights follow the usual convention for these benchmark instances:
due = floor(tightness * total processing time of the job); the first 20 % of the jobs get weight 4
(important customers), the next 60 % weight 2, the last 20 % weight 1.
"""
from __future__ import annotations

from fractions import Fraction

from .instance import Instance, Schedule, job_completions


def due_dates(inst: Instance, tightness: str):
    f = Fraction(tightness)                          # exact, so 1.3 * 100 is 130 and not 129.99
    return [int(f * sum(min(t for _, t in alts) for alts in job)) for job in inst.jobs]


def job_weights(n_jobs: int):
    a, b = round(0.2 * n_jobs), round(0.8 * n_jobs)
    return [4 if j < a else 2 if j < b else 1 for j in range(n_jobs)]


def weighted_tardiness(inst: Instance, sched: Schedule, due, weight):
    return sum(w * max(0, c - d) for c, d, w in zip(job_completions(inst, sched), due, weight))
