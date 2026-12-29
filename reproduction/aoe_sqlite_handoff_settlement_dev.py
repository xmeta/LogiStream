"""Private development fixture: one SQLite connection, no production receipt authority."""
from dataclasses import dataclass, replace
import sqlite3
from contextlib import closing


@dataclass(frozen=True)
class Receipt:
    attempt: str
    logical: str
    raw_tip: str
    body: bytes
    units: int


PIN = Receipt("attempt-a", "request-7", "synthetic-tip-3", b"synthetic-body", 2)


class Injected(RuntimeError):
    pass


def receive(db, receipt, *, interrupt=""):
    # PIN is the independent fixture ledger, never received from the producer.
    if (type(receipt) is not Receipt or type(receipt.units) is not int
            or receipt != PIN):
        return "UNKNOWN"
    with db:
        db.execute("BEGIN IMMEDIATE")
        old = db.execute(
            "SELECT logical,units FROM settlement WHERE attempt=?", (receipt.attempt,)).fetchone()
        if old is not None:
            body = db.execute(
                "SELECT logical,raw_tip,body FROM handoff WHERE attempt=?", (receipt.attempt,)).fetchone()
            if old != (receipt.logical, receipt.units) or body != (
                    receipt.logical, receipt.raw_tip, receipt.body):
                return "UNKNOWN"
            return "DUPLICATE"
        db.execute("INSERT INTO settlement VALUES (?,?,?)",
                   (receipt.attempt, receipt.logical, receipt.units))
        if interrupt == "after-settlement":
            assert rows(db) == (1, 0, 2)
            raise Injected(interrupt)
        db.execute("INSERT INTO handoff VALUES (?,?,?,?)",
                   (receipt.attempt, receipt.logical, receipt.raw_tip, receipt.body))
        if interrupt == "before-commit":
            assert rows(db) == (1, 1, 2)
            raise Injected(interrupt)
    return "ACCEPTED"


def rows(db):
    return db.execute("SELECT (SELECT count(*) FROM settlement),"
                      "(SELECT count(*) FROM handoff),"
                      "(SELECT coalesce(sum(units),0) FROM settlement)").fetchone()


def create_schema(db):
    """Two relational tables; also reused on a file by the #586 multi-process control."""
    db.execute("PRAGMA foreign_keys=ON")
    db.execute("CREATE TABLE settlement(attempt TEXT PRIMARY KEY, logical TEXT NOT NULL UNIQUE,"
               "units INTEGER NOT NULL CHECK(units>0), UNIQUE(attempt,logical))")
    db.execute("CREATE TABLE handoff(attempt TEXT PRIMARY KEY, logical TEXT NOT NULL,"
               "raw_tip TEXT NOT NULL, body BLOB NOT NULL,"
               "FOREIGN KEY(attempt,logical) REFERENCES settlement(attempt,logical))")


def demonstration():
    if not __debug__:
        raise RuntimeError("run this fixture without -O; its internal checks use assert")
    with closing(sqlite3.connect(":memory:", isolation_level=None)) as db:
        create_schema(db)
        for phase in ("after-settlement", "before-commit"):
            try:
                receive(db, PIN, interrupt=phase)
            except Injected as e:
                assert str(e) == phase
            else:
                raise AssertionError("injection did not execute")
            assert not db.in_transaction and rows(db) == (0, 0, 0)
        bad = [replace(PIN, attempt="other"), replace(PIN, logical="other"),
               replace(PIN, raw_tip="other"), replace(PIN, body=b"other"),
               replace(PIN, units=3)]
        assert all(receive(db, r) == "UNKNOWN" and rows(db) == (0, 0, 0) for r in bad)
        assert receive(db, PIN) == "ACCEPTED" and rows(db) == (1, 1, 2)
        assert receive(db, PIN) == "DUPLICATE" and rows(db) == (1, 1, 2)
        assert all(receive(db, r) == "UNKNOWN" and rows(db) == (1, 1, 2) for r in bad)
        assert db.execute("SELECT s.attempt,s.logical,h.raw_tip,h.body,s.units "
                          "FROM settlement s JOIN handoff h USING(attempt,logical)").fetchone() == (
                              PIN.attempt, PIN.logical, PIN.raw_tip, PIN.body, PIN.units)
        print("rollback=2/2 rejects=10/10 success=1 duplicates=1 charged-logical-units=2")


if __name__ == "__main__":
    demonstration()
