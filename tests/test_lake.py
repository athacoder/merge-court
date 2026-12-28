import pyarrow as pa
import pytest

from mergecourt.court import by_answers
from mergecourt.lake import Branch, Lake, Moved, same
from mergecourt.truth import equal

START = {
    "stock": pa.table({"id": [1, 2], "n": [5, 6]}),
    "notes": pa.table({"id": [1], "text": ["hello"]}),
}


@pytest.fixture
def lake(tmp_path):
    return Lake.create(tmp_path / "lake", START)


def test_a_commit_moves_every_table_at_once_and_old_ones_stay_readable(lake):
    first = lake.head()
    b = Branch(lake.read(first))
    b.change("UPDATE stock SET n = n - 1 WHERE id = 1")
    b.change("UPDATE notes SET text = 'sold'")
    second = lake.publish(b.state(), first, "a", b.log)
    now = lake.read(lake.head())
    assert now["stock"].to_pylist()[0]["n"] == 4 and now["notes"]["text"][0].as_py() == "sold"
    assert equal(lake.read(first), START)
    assert [c.id for c in lake.since(first.id)] == [second.id]
    assert [s.sql for s in lake.head().log] == [s.sql for s in b.log]


def test_only_changed_tables_get_a_new_snapshot(lake):
    first = lake.head()
    b = Branch(lake.read(first))
    b.change("UPDATE stock SET n = 0")
    second = lake.publish(b.state(), first, "a", b.log)
    assert second.snapshots["notes"] == first.snapshots["notes"]
    assert second.snapshots["stock"] != first.snapshots["stock"]


def test_publishing_on_an_old_main_changes_nothing(lake):
    start = lake.head()
    branches = [Branch(lake.read(start)) for _ in range(2)]
    for i, b in enumerate(branches):
        b.change(f"UPDATE stock SET n = {i}")
    winner = lake.publish(branches[0].state(), start, "a", [])
    with pytest.raises(Moved):
        lake.publish(branches[1].state(), start, "b", [])
    assert lake.head().id == winner.id
    assert same(lake.read(lake.head())["stock"], branches[0].state()["stock"])


def test_three_agents_merge_one_after_the_other(lake):
    """The whole path: branches from one start, judged and published in turn."""
    start = lake.head()
    base = lake.read(start)
    for n in range(3):
        b = Branch(base)
        b.ask("SELECT count(*) FROM stock")
        b.change("UPDATE stock SET n = n - 1 WHERE id = 1")
        v = by_answers(
            lake.read(lake.head()), [c.log for c in lake.since(start.id)], b.state(), b.log
        )
        assert v.passed and v.how == "after"
        lake.publish(v.state, lake.head(), f"agent {n}", b.log)
    assert lake.read(lake.head())["stock"].to_pylist()[0]["n"] == 2
    assert len(lake.since(start.id)) == 3


def test_a_branch_has_no_way_out_to_files(tmp_path):
    b = Branch(START)
    out = (tmp_path / "x.csv").as_posix()
    assert b.ask(f"SELECT * FROM read_csv('{out}')")[0][0] == "error"
    with pytest.raises(RuntimeError):
        b.change(f"COPY stock TO '{out}'")
    assert not (tmp_path / "x.csv").exists()
