"""Three ways to decide whether a branch can join main.

`by_table` and `by_cell` look only at what was written, as today's tools do. `by_answers` replays
what the agent asked. If every answer is the same as before, the agent would have made the same
changes, so the replayed result is what it would have done had it come second.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from .lake import Branch, Commit, Lake, Moved, State, Step, answer, rows, same


@dataclass
class Changed:
    """A question whose answer is different now."""

    sql: str
    then: list | None
    now: list | None


@dataclass
class Verdict:
    passed: bool
    state: State | None = None
    how: str = ""  # after, before or merged; if not passed, why
    changed: list[Changed] = field(default_factory=list)


def by_table(base: State, main: State, branch: State) -> Verdict:
    """Refuses when both sides changed the same table."""
    both = [t for t in base if not same(base[t], main[t]) and not same(base[t], branch[t])]
    if both:
        return Verdict(False, how=f"both changed {', '.join(both)}")
    out = {t: main[t] if same(base[t], branch[t]) else branch[t] for t in base}
    return Verdict(True, out, "merged")


def by_cell(base: State, main: State, branch: State) -> Verdict:
    """Refuses when both sides set the same column of the same row to different values."""
    out = {}
    for t in base:
        b, m, r = rows(base[t]), rows(main[t]), rows(branch[t])
        merged = {}
        for id in sorted({*b, *m, *r}):
            old, ours, theirs = b.get(id), m.get(id), r.get(id)
            if ours in (old, theirs):
                row = theirs
            elif theirs == old:
                row = ours
            elif old is None or ours is None or theirs is None:
                return Verdict(False, how=f"{t} {id} was added or removed differently")
            else:
                row = {}
                for c in old:
                    if ours[c] != old[c] and theirs[c] != old[c] and ours[c] != theirs[c]:
                        return Verdict(False, how=f"both changed {t}.{c} of {id}")
                    row[c] = theirs[c] if theirs[c] != old[c] else ours[c]
            if row is not None:
                merged[id] = row
        out[t] = type(base[t]).from_pylist([*merged.values()], schema=base[t].schema)
    return Verdict(True, out, "merged")


def replay(state: State, log: list[Step]) -> tuple[State, list[Changed]]:
    """Run a log on another state, and collect every answer that is different now."""
    branch, changed = Branch(state), []
    try:
        for step in log:
            now = answer(branch.db, step.sql)
            failed = now[:1] and now[0][0] == "error"
            if now != step.answer and (step.answer is not None or failed):
                changed.append(Changed(step.sql, step.answer, now))
        return branch.state(), changed
    finally:
        branch.close()


def by_answers(main: State, since: list[list[Step]], branch: State, log: list[Step]) -> Verdict:
    """`since` are the logs of what main got after the branch started, oldest first."""
    state, changed = replay(main, log)
    if not changed:
        return Verdict(True, state, "after")
    # Perhaps the branch fits before the others instead: did it change any answer of theirs?
    state = branch
    for other in since:
        state, upset = replay(state, other)
        if upset:
            return Verdict(False, how="an answer changed", changed=changed)
    return Verdict(True, state, "before")


def settle(lake: Lake, start: Commit, branch: Branch, author: str) -> Verdict:
    """Judge a branch that began at `start`, and publish it if it passes."""
    while True:
        head = lake.head()
        since = [c.log for c in lake.since(start.id)]
        v = by_answers(lake.read(head), since, branch.state(), branch.log)
        if not v.passed:
            return v
        try:
            lake.publish(v.state, head, author, branch.log)
            return v
        except Moved:
            continue  # someone was faster: judge against the new main


def explain(v: Verdict) -> str:
    """What to tell the agent when its branch comes back."""
    lines = ["Your changes were not merged. Since you started, these answers have changed:"]
    for c in v.changed:
        lines += [f"\n{c.sql}", f"  you saw: {_short(c.then)}", f"  now:     {_short(c.now)}"]
    return "\n".join([*lines, "\nLook again and decide whether your change is still right."])


def _short(answer: list | None) -> str:
    text = str(answer)
    return text if len(text) < 200 else text[:200] + " ..."
