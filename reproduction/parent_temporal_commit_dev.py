"""Private one-profile SQLite witness; never attach this writer to an existing DB."""
from dataclasses import dataclass
from datetime import date
from hashlib import sha256
import json
from pathlib import Path
import sqlite3
from typing import NamedTuple

from logistream.core import gkr, gkr_replay
from logistream.core.ledger import GENESIS, Ledger, Record, encode, solve, transition

_ATOM, _ASK = "parent(a,b)", "ancestor(a,b)"
_PROFILE = ("REPORTED", "ADMIT", "RETRACT", "ADMIT")
_VERSION = "parent-gkr-commit-dev/1"


@dataclass(frozen=True)
class Annotation:
    known: date
    valid: date | None
    evidence: str
    trust: str


@dataclass(frozen=True)
class BirthAnnotation:
    known: date
    valid: date | None
    evidence: str
    trust: str
    birth_month: tuple[int, int] | None


@dataclass(frozen=True)
class Pin:
    owner: str
    raw_tip: str
    commit_tip: str


class CutEvaluation(NamedTuple):
    native_status: str
    native_and_temporal_yes: bool
    temporal_result: gkr.Result
    temporal_inputs: tuple


def _owner_ok(owner):
    return (type(owner) is str and 1 <= len(owner) <= 64
            and owner.isascii() and owner.isprintable() and bool(owner.strip()))


def _wire(*data):
    return json.dumps(data, ensure_ascii=True, separators=(",", ":")).encode("ascii")


def _root(owner, birth=False):
    return Pin(owner, GENESIS, sha256(_wire(_version(birth), owner, GENESIS)).hexdigest())


def _digest(prior, end, raw_tip, annotations, birth=False):
    return sha256(_wire(_version(birth), prior.owner, prior.commit_tip, end,
                        raw_tip, annotations)).hexdigest()


def _version(birth):
    return "parent-birth-month-commit-dev/1" if birth else _VERSION


def _annotations(offset, rows, side, birth=False):
    expected_type = BirthAnnotation if birth else Annotation
    if tuple(map(type, side)) != (expected_type,) * len(side):
        raise ValueError("annotation type")
    expected = [i for i, r in enumerate(rows, offset + 1) if r.status != "REPORTED"]
    if len(side) != len(expected):
        raise ValueError("annotation coverage")
    packed = []
    for n, a in zip(expected, side):
        if (type(a.known) is not date
                or (a.valid is not None if n == 3 else type(a.valid) is not date)
                or type(a.evidence) is not str or not 1 <= len(a.evidence) <= 96
                or not a.evidence.isascii() or not a.evidence.isprintable() or not a.evidence.strip()
                or type(a.trust) is not str or a.trust not in ("Reported", "Observed")):
            raise ValueError("annotation profile")
        record = (n, a.known.isoformat(),
                  None if a.valid is None else a.valid.isoformat(), a.evidence, a.trust)
        if birth:
            ym = a.birth_month
            if n == 3:
                if ym is not None:
                    raise ValueError("withdrawal has no birth value")
                ym = (None, None)
            elif (type(ym) is not tuple or len(ym) != 2
                  or any(type(part) is not int for part in ym)):
                raise ValueError("exact birth month required")
            else:
                date(*ym, 1)
            record += ym
        packed.append(record)
    return packed


def _native_cut(ledger, head, end):
    snap, rows, tip = ledger.read(head, version=end)
    return snap, rows, tip


def _inspect(ledger, authority, birth=False):
    if (type(authority) is not Pin or not _owner_ok(authority.owner)
            or type(authority.raw_tip) is not str or type(authority.commit_tip) is not str):
        raise ValueError("external pin")
    db = ledger.db
    if db.execute("SELECT owner FROM dev_owner").fetchall() != [(authority.owner,)]:
        raise ValueError("owner mismatch")
    _, rows, _ = ledger.read(authority.raw_tip)
    n = len(rows)
    if n not in (0, 2, 4) or any(r.raw != _ATOM for r in rows) or tuple(
            r.status for r in rows) != _PROFILE[:n]:
        raise ValueError("outside fixed raw profile")
    side = db.execute("SELECT * FROM dev_annotation ORDER BY n").fetchall()
    if birth:
        anns = tuple(BirthAnnotation(date.fromisoformat(known),
                                     None if valid is None else date.fromisoformat(valid),
                                     evidence, trust,
                                     None if year is None and month is None else (year, month))
                     for _, known, valid, evidence, trust, year, month in side)
    else:
        anns = tuple(Annotation(date.fromisoformat(known),
                                None if valid is None else date.fromisoformat(valid),
                                evidence, trust)
                     for _, known, valid, evidence, trust in side)
    if _annotations(0, rows, anns, birth) != side or tuple(a.known for a in anns) != tuple(
            sorted(a.known for a in anns)):
        raise ValueError("noncanonical annotations")
    marks = db.execute("SELECT * FROM dev_commit ORDER BY n").fetchall()
    ends = tuple(mark[0] for mark in marks)
    if ends not in {0: ((),), 2: ((2,),), 4: ((4,), (2, 4))}[n]:
        raise ValueError("missing commit boundary")
    prior, start = _root(authority.owner, birth), 0
    for end, tip, digest in marks:
        actual_tip = _native_cut(ledger, authority.raw_tip, end)[2]
        if tip != actual_tip or digest != _digest(
                prior, end, actual_tip, [item for item in side if start < item[0] <= end], birth):
            raise ValueError("commit mismatch")
        prior, start = Pin(authority.owner, tip, digest), end
    if prior != authority:
        raise ValueError("trusted pin mismatch")
    return rows, dict(zip((x[0] for x in side), anns)), ends


class NewFixture:
    """Creates one new synthetic DB; inserts only through this test adapter."""

    _birth_month_profile = False

    def __init__(self, path, owner):
        if not _owner_ok(owner):
            raise ValueError("unsupported owner")
        path = Path(path)
        path.touch(exist_ok=False)
        self._ledger = Ledger(path)
        db = self._ledger.db
        with db:
            db.execute("BEGIN IMMEDIATE")
            db.execute("CREATE TABLE dev_owner (owner TEXT NOT NULL)")
            db.execute("INSERT INTO dev_owner VALUES (?)", (owner,))
            if self._birth_month_profile:
                db.execute("""CREATE TABLE dev_annotation (
                    n INTEGER PRIMARY KEY NOT NULL, known TEXT NOT NULL, valid TEXT,
                    evidence TEXT NOT NULL, trust TEXT NOT NULL, year INTEGER, month INTEGER)""")
            else:
                db.execute("""CREATE TABLE dev_annotation (
                n INTEGER PRIMARY KEY NOT NULL, known TEXT NOT NULL, valid TEXT,
                evidence TEXT NOT NULL, trust TEXT NOT NULL)""")
            db.execute("""CREATE TABLE dev_commit (
                n INTEGER PRIMARY KEY NOT NULL, raw_tip TEXT NOT NULL, digest TEXT NOT NULL)""")
        self.initial = _root(owner, self._birth_month_profile)

    def append(self, prior, batch, annotations, *, interrupt=None):
        """The only write entry. Injection rolls back before actual COMMIT."""
        if type(batch) is not tuple or type(annotations) is not tuple or any(
                type(r) is not Record for r in batch):
            raise ValueError("fixed typed batch")
        ledger, db = self._ledger, self._ledger.db
        with db:
            db.execute("BEGIN IMMEDIATE")
            rows, old_anns, _ = _inspect(ledger, prior, self._birth_month_profile)
            start, end = len(rows), len(rows) + len(batch)
            if ((start, end) not in ((0, 2), (0, 4), (2, 4))
                    or tuple(r.status for r in batch) != _PROFILE[start:end]
                    or any(r.raw != _ATOM for r in batch)):
                raise ValueError("unsupported batch")
            packed = _annotations(start, batch, annotations, self._birth_month_profile)
            exists = tuple(old_anns.values()) + annotations
            if tuple(a.known for a in exists) != tuple(sorted(a.known for a in exists)):
                raise ValueError("knowledge order")
            snap, history, prev = ledger.read(prior.raw_tip)
            rebuilt, active = [], {}
            for record in history:
                transition(rebuilt, active, record)
            history = rebuilt
            if frozenset(active.values()) != snap.facts:
                raise ValueError("prior active mismatch")
            for record in batch:
                transition(history, active, record)
                payload, prev = encode(prev, record)
                db.execute("INSERT INTO events VALUES (?, ?, ?)", (len(history), payload, prev))
            if interrupt == "raw":
                raise InterruptedError("after raw")
            insert = ("INSERT INTO dev_annotation VALUES (?, ?, ?, ?, ?, ?, ?)"
                      if self._birth_month_profile else "INSERT INTO dev_annotation VALUES (?, ?, ?, ?, ?)")
            db.executemany(insert, packed)
            if interrupt == "annotations":
                raise InterruptedError("after annotations")
            digest = _digest(prior, end, prev, packed, self._birth_month_profile)
            db.execute("INSERT INTO dev_commit VALUES (?, ?, ?)", (end, prev, digest))
            if interrupt == "marker":
                raise InterruptedError("after marker")
            following = Pin(prior.owner, prev, digest)
            _inspect(ledger, following, self._birth_month_profile)  # Compare using real read inside the transaction.
        return following  # Not an atomic update to anyone's external pin.

    def close(self):
        self._ledger.close()


def reopen(path, authority, cut, query):
    """Read-only reopen with caller-provided pin; None means no usable cut."""
    if (type(cut) is not int or type(query) is not gkr.Query
            or (query.entity, query.attribute, query.context) !=
               ("a", "parent_b", gkr.Context("UTC"))):
        return None
    try:
        db = sqlite3.connect(Path(path).resolve().as_uri() + "?mode=ro", uri=True)
    except (OSError, sqlite3.Error, ValueError):
        return None
    # The public Ledger constructor is not a read-only open operation.
    reader = Ledger.__new__(Ledger)
    reader.db = db
    try:
        db.execute("BEGIN")
        _, anns, ends = _inspect(reader, authority)
        if cut not in ends:
            return None
        snap, _, tip = _native_cut(reader, authority.raw_tip, cut)
        store = gkr.Store()
        for n in range(2, cut + 1):
            a = anns[n]
            if n == 3:
                item = gkr.Retraction("retract-3", "a", a.known, "UTC", a.evidence,
                                      a.trust, "raw1-admit2")
            else:
                item = gkr.Fact("raw1-admit" + str(n), "a", a.known, "UTC",
                                a.evidence, a.trust, "parent_b", True, a.valid)
            store.append(item)
        mark = gkr_replay.pin(store)
        bound = gkr_replay.bind(store, mark, query, 50)
        result = gkr_replay.replay(store, mark, query, 50, bound)
        if result is None:
            return None
        native = solve(snap, tip, _ASK)
        # Two positive answers, not proof of a shared ADMIT generation
        # or of visibility on the caller's historical knowledge day.
        both_yes = (native.status == "VERIFIED" and native.recheck(snap, tip, _ASK)
                    and result.status == "VALUE" and result.value is True)
        return CutEvaluation(native.status, both_yes, result, bound.inputs)
    except (ValueError, TypeError, OverflowError, sqlite3.Error, OSError):
        return None
    finally:
        reader.close()
