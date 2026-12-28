import random

import pyarrow as pa
import pytest

from mergecourt.agent import allowed
from mergecourt.court import by_answers, by_cell, by_table
from mergecourt.jobs import JOBS, shop
from mergecourt.lake import Branch
from mergecourt.truth import do, equal, hear

BASE = {
    "staff": pa.table({"id": [1, 2], "on_duty": [1, 1], "phone": ["a", "b"]}),
    "prices": pa.table({"id": [1], "cents": [1000]}),
}


def off(who):
    def run(b):
        if b.ask("SELECT count(*) FROM staff WHERE on_duty = 1")[0][0] > 1:
            b.change(f"UPDATE staff SET on_duty = 0 WHERE id = {who}")

    return run


def run(sql):
    return lambda b: b.change(sql)


def judge(first, second, base=BASE):
    (a, a_log), (b, b_log) = do(base, first), do(base, second)
    return by_table(base, a, b), by_cell(base, a, b), by_answers(a, [a_log], b, b_log)


def test_two_people_go_off_duty():
    table, cell, answers = judge(off(1), off(2))
    assert not table.passed
    assert cell.passed and cell.state["staff"]["on_duty"].to_pylist() == [0, 0]  # nobody left
    assert not answers.passed
    [c] = answers.changed
    assert (c.then, c.now) == ([[2]], [[1]])


def test_different_columns_of_one_table_are_fine():
    table, cell, answers = judge(off(1), run("UPDATE staff SET phone = 'c' WHERE id = 1"))
    assert not table.passed and cell.passed and answers.passed
    assert equal(cell.state, answers.state)


def test_the_same_raise_twice_is_two_raises():
    raise_ = run("UPDATE prices SET cents = cents * 110 // 100")
    _, cell, answers = judge(raise_, raise_)
    assert cell.state["prices"]["cents"][0].as_py() == 1100  # one of them is lost
    assert answers.state["prices"]["cents"][0].as_py() == 1210


def test_it_can_go_before_when_it_cannot_go_after():
    def note(b):
        n = b.ask("SELECT sum(on_duty) FROM staff")[0][0]
        b.change(f"UPDATE prices SET cents = {n}")

    _, _, v = judge(off(1), note)
    assert v.passed and v.how == "before" and v.state["prices"]["cents"][0].as_py() == 2


def test_cells_added_and_removed():
    add = "INSERT INTO prices VALUES (2, {})"
    drop = "DELETE FROM prices WHERE id = 1"
    change = "UPDATE prices SET cents = 5 WHERE id = 1"
    assert not judge(run(add.format(1)), run(add.format(2)))[1].passed
    assert judge(run(add.format(1)), run(add.format(1)))[1].passed
    assert not judge(run(drop), run(change))[1].passed
    assert judge(run(drop), run(drop))[1].state["prices"].num_rows == 0
    assert judge(run(drop), run(add.format(7)))[1].state["prices"]["id"].to_pylist() == [2]


def test_row_order_only_matters_when_asked_for():
    b = Branch({"t": pa.table({"id": [2, 1]})})
    assert b.ask("SELECT id FROM t") == [(1,), (2,)]
    assert b.ask("SELECT id FROM t ORDER BY id DESC") == [(2,), (1,)]


def test_an_error_is_an_answer():
    """The question worked on the branch and fails on main now."""

    def look(b):
        b.ask("SELECT error('zero') FROM prices WHERE cents = 0")
        b.change("UPDATE staff SET phone = 'z' WHERE id = 2")

    def zero(b):
        if b.ask("SELECT phone FROM staff WHERE id = 2") == [("b",)]:
            b.change("UPDATE prices SET cents = 0")

    _, _, v = judge(zero, look)
    assert not v.passed and v.changed[0].then == [] and v.changed[0].now[0][0] == "error"


@pytest.mark.parametrize("part", range(4))
def test_replaying_answers_is_never_wrong(part):
    """Random jobs against the truth: what it lets through equals doing one after the other."""
    seen = {"right": 0, "refused": 0}
    for k in range(25):
        r = random.Random(1000 * part + k)
        jobs = [r.choice(JOBS)(r) for _ in range(2)]
        seen[hear(shop(k), jobs[0].run, jobs[1].run).by_answers] += 1  # KeyError if wrong
    assert seen["right"] > 15


def test_models_may_only_look_and_change_rows():
    assert allowed("SELECT 1") is None and allowed("UPDATE t SET a = 1") is None
    for sql in (
        "DROP TABLE staff",
        "SELECT 1; SELECT 2",
        "ATTACH 'x.db'",
        "COPY t TO 'x'",
        "",
        "hm",
    ):
        assert allowed(sql)
