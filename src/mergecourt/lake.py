"""Iceberg tables with commits and branches over all of them at once.

A commit is a row that names one snapshot of every table, and keeps the log of what its author
asked and changed. Moving a branch to a new commit is one row in one database, so readers see all
tables change together or none.
"""

from __future__ import annotations

import json
import sqlite3
import uuid
from contextlib import closing
from dataclasses import dataclass
from pathlib import Path

import duckdb
import pyarrow as pa
from pyiceberg.catalog.sql import SqlCatalog

State = dict[str, pa.Table]  # every table has a whole-number column `id`, unique within it


@dataclass(frozen=True)
class Step:
    """One statement. `answer` is what the author was shown, or None if nothing was."""

    sql: str
    answer: list | None = None


class Moved(Exception):
    """Someone else published first. Judge again."""


@dataclass(frozen=True)
class Commit:
    id: str
    parent: str | None
    author: str
    snapshots: dict[str, int]
    log: list[Step]


class Lake:
    def __init__(self, folder: Path):
        folder.mkdir(parents=True, exist_ok=True)
        self.catalog = SqlCatalog(
            "lake",
            uri=f"sqlite:///{(folder / 'catalog.db').as_posix()}",
            warehouse=(folder / "tables").resolve().as_uri(),
            # The default file reader does not understand Windows drive letters.
            **{"py-io-impl": "pyiceberg.io.fsspec.FsspecFileIO"},
        )
        self.path = folder / "commits.db"
        with self._db() as db:
            db.executescript(
                "CREATE TABLE IF NOT EXISTS commits "
                "(id TEXT PRIMARY KEY, parent TEXT, author TEXT, snapshots TEXT, log TEXT);"
                "CREATE TABLE IF NOT EXISTS refs (name TEXT PRIMARY KEY, commit_id TEXT);"
            )

    def _db(self):
        return closing(sqlite3.connect(self.path, isolation_level=None, timeout=20))

    @classmethod
    def create(cls, folder: Path, tables: State) -> Lake:
        lake = cls(folder)
        lake.catalog.create_namespace("lake")
        snapshots = {}
        for name, data in tables.items():
            table = lake.catalog.create_table(f"lake.{name}", schema=data.schema)
            table.append(data)
            snapshots[name] = table.current_snapshot().snapshot_id
        with lake._db() as db:
            lake._insert(db, Commit("0", None, "setup", snapshots, []))
            db.execute("INSERT INTO refs VALUES ('main', '0')")
        return lake

    def head(self, ref: str = "main") -> Commit:
        with self._db() as db:
            row = db.execute("SELECT commit_id FROM refs WHERE name = ?", [ref]).fetchone()
        return self.commit(row[0])

    def commit(self, id: str) -> Commit:
        with self._db() as db:
            _, parent, author, snapshots, log = db.execute(
                "SELECT * FROM commits WHERE id = ?", [id]
            ).fetchone()
        return Commit(
            id, parent, author, json.loads(snapshots), [Step(*s) for s in json.loads(log)]
        )

    def since(self, base: str) -> list[Commit]:
        """What main got after `base`, oldest first."""
        out, at = [], self.head()
        while at.id != base:
            out.append(at)
            at = self.commit(at.parent)
        return out[::-1]

    def read(self, commit: Commit) -> State:
        return {
            name: self.catalog.load_table(f"lake.{name}").scan(snapshot_id=s).to_arrow()
            for name, s in commit.snapshots.items()
        }

    def publish(self, state: State, onto: Commit, author: str, log: list[Step]) -> Commit:
        """Write the tables that changed, then move main. Raises `Moved` if main is elsewhere.

        If this stops halfway, the new snapshots exist but no commit names them.
        """
        id, before = uuid.uuid4().hex[:12], self.read(onto)
        snapshots = dict(onto.snapshots)
        for name, data in state.items():
            if same(before[name], data):
                continue
            table = self.catalog.load_table(f"lake.{name}")
            # The Iceberg branch keeps this snapshot from being cleaned up.
            table.manage_snapshots().create_branch(onto.snapshots[name], id).commit()
            table.overwrite(data.cast(table.schema().as_arrow()), branch=id)
            snapshots[name] = table.refresh().snapshot_by_name(id).snapshot_id
        commit = Commit(id, onto.id, author, snapshots, log)
        with self._db() as db:
            db.execute("BEGIN IMMEDIATE")
            moved = db.execute(
                "UPDATE refs SET commit_id = ? WHERE name = 'main' AND commit_id = ?", [id, onto.id]
            )
            if moved.rowcount != 1:
                db.execute("ROLLBACK")
                raise Moved
            self._insert(db, commit)
            db.execute("COMMIT")
        return commit

    @staticmethod
    def _insert(db, c: Commit) -> None:
        log = json.dumps([[s.sql, s.answer] for s in c.log])
        db.execute(
            "INSERT INTO commits VALUES (?, ?, ?, ?, ?)",
            [c.id, c.parent, c.author, json.dumps(c.snapshots), log],
        )


class Branch:
    """A private copy of the tables that takes SQL and writes down every statement."""

    def __init__(self, state: State):
        # A model may write any SQL. It gets no files and no network.
        self.db = duckdb.connect(config={"threads": 1, "enable_external_access": False})
        self.log: list[Step] = []
        self.names = list(state)
        for name, data in state.items():
            self.db.register("incoming", data)
            self.db.execute(f'CREATE TABLE "{name}" AS SELECT * FROM incoming')
            self.db.unregister("incoming")

    def ask(self, sql: str) -> list[tuple]:
        """A question. The answer goes in the log."""
        rows = answer(self.db, sql)
        self.log.append(Step(sql, rows))
        return [tuple(r) for r in rows]

    def change(self, sql: str, shown: bool = False) -> int:
        """A change. With `shown`, the author sees how many rows it touched: an answer too."""
        rows = answer(self.db, sql)
        if not shown and rows[0][0] == "error":
            raise RuntimeError(rows[0][1])
        self.log.append(Step(sql, rows if shown else None))
        return rows[0][0]

    def state(self) -> State:
        return {n: self.db.sql(f'SELECT * FROM "{n}" ORDER BY id').to_arrow_table()
                for n in self.names}  # fmt: skip

    def close(self) -> None:
        self.db.close()


def answer(db: duckdb.DuckDBPyConnection, sql: str) -> list:
    """The rows, as JSON would give them back. Without ORDER BY their order means nothing.

    An error is an answer too: it can depend on the data, and the author acts on it.
    """
    try:
        rows = json.loads(json.dumps(db.execute(sql).fetchall(), default=str))
    except duckdb.Error as e:
        return [["error", str(e)]]
    return rows if "order by" in sql.lower() else sorted(rows, key=repr)


def same(a: pa.Table, b: pa.Table) -> bool:
    return rows(a) == rows(b)


def rows(t: pa.Table) -> dict[int, dict]:
    return {r["id"]: r for r in t.to_pylist()}
