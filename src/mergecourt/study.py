"""How often each check lets a wrong merge through, or stops one that was fine."""

from __future__ import annotations

import json
import random
import statistics
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from itertools import combinations_with_replacement
from pathlib import Path

from . import agent, court
from .jobs import JOBS, shop
from .lake import State, Step, rows
from .truth import do, equal, hear

CHECKS = ("by_table", "by_cell", "by_answers")


def pair(task: tuple[int, int, int]) -> dict:
    """`n` shops where these two jobs meet."""
    i, j, n = task
    count, how, example = Counter(), Counter(), None
    for k in range(n):
        r = random.Random(f"{i} {j} {k}")
        a, b = JOBS[i](r), JOBS[j](r)
        if k % 2:
            a, b = b, a  # neither job always comes first
        case = hear(shop(r.randrange(10**6)), a.run, b.run)
        side = "collide" if case.collide else "fine"
        for c in CHECKS:
            count[f"{side} {c} {getattr(case, c)}"] += 1
        how[f"{side} {case.how}"] += 1
        # The clearest story: the cells merge without complaint, and the result is wrong.
        if case.by_cell == "wrong" and example is None and case.verdict.changed:
            example = {"first": a.text, "second": b.text,
                       "changed": [vars(c) for c in case.verdict.changed][:3]}  # fmt: skip
    r = random.Random(0)
    return {"jobs": [JOBS[i](r).kind, JOBS[j](r).kind], "n": n, "count": dict(count),
            "how": dict(how), "example": example}  # fmt: skip


def coded(path: Path, n: int = 60, workers: int = 8) -> list[dict]:
    tasks = [(i, j, n) for i, j in combinations_with_replacement(range(len(JOBS)), 2)]
    with ProcessPoolExecutor(workers) as pool:
        out = list(pool.map(pair, tasks))
    path.write_text(json.dumps(out, indent=1, allow_nan=False), encoding="utf-8")
    return out


def total(pairs: list[dict]) -> dict:
    """Rates over all pairs of jobs, each pair weighing the same."""
    count = Counter()
    for p in pairs:
        count.update(p["count"])
    collide = sum(v for k, v in count.items() if k.startswith("collide by_cell"))
    fine = sum(v for k, v in count.items() if k.startswith("fine by_cell"))
    how = Counter()
    for p in pairs:
        how.update(p["how"])
    wrong = [(p["jobs"], p["count"].get("collide by_cell wrong", 0)) for p in pairs]
    return {
        "cases": collide + fine,
        "pairs": len(pairs),
        "pairs_wrong": sum(n > 0 for _, n in wrong),
        "wrong_same_job": sum(n for (a, b), n in wrong if a == b),
        "collide": collide,
        "fine": fine,
        "wrong": {c: count[f"collide {c} wrong"] for c in CHECKS},
        "stopped": {c: count[f"fine {c} refused"] for c in CHECKS},
        "solved": count["collide by_answers right"],
        "how": dict(how),
        "median_pair": statistics.median(
            sum(v for k, v in p["count"].items() if k.startswith("collide by_cell")) / p["n"]
            for p in pairs
        ),
    }


def pick(n: int) -> list[tuple]:
    """Pairs that touch the same table: half collide when the jobs are done by code, half do not."""
    want, out, k = {True: n // 2, False: n - n // 2}, [], 0
    while any(want.values()):
        k += 1
        r = random.Random(f"model {k}")
        a, b = r.choice(JOBS)(r), r.choice(JOBS)(r)
        seed = r.randrange(10**6)
        case = hear(shop(seed), a.run, b.run)
        if case.by_table == "refused" and want[case.collide]:
            want[case.collide] -= 1
            out.append((seed, a, b))
    return out


def modelled(path: Path, n: int = 40, model: str = agent.MODEL) -> None:
    """The same question with a real model. One line per case, so a stopped run can go on."""
    done = path.read_text(encoding="utf-8").splitlines() if path.exists() else []
    for seed, a, b in pick(n)[len(done) :]:
        base = shop(seed)
        first, second = agent.work(base, a.text, model), agent.work(base, b.text, model)
        # The truth: the model really does the other job afterwards, seeing the new tables.
        later = agent.work(first["state"], b.text, model)
        earlier = agent.work(second["state"], a.text, model)
        serial = [later["state"], earlier["state"]]

        def grade(v: court.Verdict, serial=serial) -> str:
            if not v.passed:
                return "refused"
            return "right" if any(equal(v.state, s) for s in serial) else "wrong"

        sides = base, first["state"], second["state"]
        ours = court.by_answers(sides[1], [first["log"]], sides[2], second["log"])
        out = {
            "jobs": [a.kind, b.kind], "tasks": [a.text, b.text],
            "by_table": grade(court.by_table(*sides)), "by_cell": grade(court.by_cell(*sides)),
            "by_answers": grade(ours), "how": ours.how,
            "changed": [vars(c) for c in ours.changed][:4],
            "logs": [_log(first["log"]), _log(second["log"])],
            "did_the_task": [equal(first["state"], do(base, a.run)[0]),
                             equal(second["state"], do(base, b.run)[0])],
            "finished": all(x["finished"] for x in (first, second, later, earlier)),
            "tokens": [first["tokens"], second["tokens"]],
        }  # fmt: skip
        with path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(out, allow_nan=False) + "\n")
        print(out["jobs"], *(out[c] for c in CHECKS), out["did_the_task"], flush=True)


def _log(log: list[Step]) -> list[dict]:
    return [{"sql": s.sql, "answer": None if s.answer is None else s.answer[:12]} for s in log]


def story(kinds: tuple[str, str], title: str) -> dict:
    """The first shop where the cells of these two jobs merge without complaint, and wrongly."""
    make = {j(random.Random(0)).kind: j for j in JOBS}
    for k in range(3000):
        r = random.Random(f"story {k}")
        a, b = make[kinds[0]](r), make[kinds[1]](r)
        seed = r.randrange(10**6)
        base = shop(seed)
        case = hear(base, a.run, b.run)
        if case.by_cell != "wrong":
            continue
        (sa, la), (sb, lb) = do(base, a.run), do(base, b.run)
        merged, after = court.by_cell(base, sa, sb).state, do(sa, b.run)[0]
        return {"title": title, "tasks": [a.text, b.text], "logs": [_log(la), _log(lb)],
                "cells": _cells(base, merged, after), "ours": case.how,
                "changed": [vars(c) for c in case.verdict.changed]}  # fmt: skip
    raise LookupError(kinds)


def _cells(base: State, merged: State, after: State) -> list[dict]:
    """Every cell that either result changed, with both values."""
    out = []
    for t in base:
        b, m, s = rows(base[t]), rows(merged[t]), rows(after[t])
        for id in sorted({*b, *m, *s}):
            for c in base[t].column_names:
                was, x, y = (side.get(id, {}).get(c) for side in (b, m, s))
                if c != "id" and not was == x == y:
                    name = b.get(id, {}).get("name") or f"{t} {id}"
                    out.append({"row": name, "column": c, "was": was, "merged": x, "serial": y})
    return out


def study(folder: Path) -> dict:
    pairs = json.loads((folder / "coded.json").read_text(encoding="utf-8"))
    path = folder / "models.jsonl"
    lines = path.read_text(encoding="utf-8").splitlines() if path.exists() else []
    cases = [json.loads(x) for x in lines]
    kept = [c for c in cases if c["finished"]]
    fine = [c for c in kept if c["by_cell"] == "right"]
    collide = [c for c in kept if c["by_cell"] != "right"]
    return {
        "jobs": [j(random.Random(0)).kind for j in JOBS],
        "pairs": pairs,
        "total": total(pairs),
        "stories": [story(k, t) for k, t in STORIES],
        "model": {
            "name": agent.MODEL,
            "cases": len(cases), "kept": len(kept), "collide": len(collide), "fine": len(fine),
            "wrong": {c: sum(x[c] == "wrong" for x in kept) for c in CHECKS},
            "stopped": {c: sum(x[c] == "refused" for x in fine) for c in CHECKS},
            "solved": sum(x["by_answers"] == "right" for x in collide),
            # The model empties the rota even when it does the jobs in turn, so emptying it by a
            # merge counts as right.
            "nobody_left": sum(
                x["jobs"] == ["go off duty"] * 2 and x["by_answers"] == "refused" for x in fine
            ),
            "did_the_task": sum(sum(x["did_the_task"]) for x in kept),
        },
    }  # fmt: skip


STORIES = [
    (("go off duty", "go off duty"), "Nobody left on duty"),
    (("raise prices", "raise prices"), "One price rise is lost"),
    (("retire product", "place order"), "An order for a retired product"),
]
