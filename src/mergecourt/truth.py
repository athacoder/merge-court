"""Two jobs from the same start, and whether each check gets them right.

Right means equal to doing one job after the other, in either order. That is not reasoned out but
done: each job really runs again on the result of the other.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from . import court
from .lake import Branch, State, Step, same

Work = Callable[[Branch], None]


def do(state: State, work: Work) -> tuple[State, list[Step]]:
    b = Branch(state)
    try:
        work(b)
        return b.state(), b.log
    finally:
        b.close()


def equal(a: State, b: State) -> bool:
    return all(same(a[t], b[t]) for t in a)


@dataclass
class Case:
    collide: bool  # putting the changed cells together is impossible or gives a wrong result
    by_table: str  # right, wrong or refused
    by_cell: str
    by_answers: str
    how: str  # for by_answers: after, before, or why not
    verdict: court.Verdict


def hear(base: State, first: Work, second: Work) -> Case:
    a, a_log = do(base, first)
    b, b_log = do(base, second)
    serial = [do(a, second)[0], do(b, first)[0]]

    def grade(v: court.Verdict) -> str:
        if not v.passed:
            return "refused"
        return "right" if any(equal(v.state, s) for s in serial) else "wrong"

    cell = grade(court.by_cell(base, a, b))
    ours = court.by_answers(a, [a_log], b, b_log)
    table = grade(court.by_table(base, a, b))
    return Case(cell != "right", table, cell, grade(ours), ours.how, ours)
