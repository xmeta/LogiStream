"""Fixed synthetic #35 commit to #409 month-age bridge; never attach to a live DB."""
from contextlib import contextmanager
from datetime import date
from pathlib import Path
import sqlite3

from logistream.core import gkr
from logistream.core.ledger import Ledger
from reproduction import gkr_age_wire_dev as wire, gkr_fixed_offset_replay_dev as fixed
from reproduction.parent_temporal_commit_dev import NewFixture, _inspect, _native_cut


class BirthMonthFixture(NewFixture):
    """New disposable DB only, with a separate typed annotation profile."""
    _birth_month_profile = True


@contextmanager
def _readonly(path):
    # The public Ledger constructor can create or change a database.
    db = sqlite3.connect(Path(path).resolve().as_uri() + "?mode=ro", uri=True)
    try:
        reader = Ledger.__new__(Ledger)
        reader.db = db
        db.execute("BEGIN")
        yield reader
    finally:
        db.close()


def _projection(path, pin, cut, *, utc, known):
    if type(cut) is not int or type(utc) is not str or type(known) is not date:
        raise ValueError("invalid query input")
    label = "UTC+01:00"
    with _readonly(path) as reader:
        rows, annotations, ends = _inspect(reader, pin, True)
        if cut not in ends or rows[1].ref != 1:
            raise ValueError("not a committed cut of the fixed history")
        if len(rows) == 4 and (rows[2].ref, rows[3].ref) != (1, 1):
            raise ValueError("different source")
        _, _, selected_tip = _native_cut(reader, pin.raw_tip, cut)
        # Rule is fixed configuration, not a fact inferred from ledger events.
        events = [gkr.Rule("age-rule", "*", date.min, label, "fixed-age-rule", "Verified",
                           "age", "completed_years", 1, date.min)]
        coordinates = {}
        for n, item in annotations.items():
            if n == 3:
                event = gkr.Retraction("raw1-withdraw3", "b", item.known, label, item.evidence,
                                       item.trust, "raw1-admit2")
            else:
                event = gkr.Fact("raw1-admit" + str(n), "b", item.known, label, item.evidence,
                                 item.trust, "birth_month", item.birth_month, item.valid,
                                 kind="BaseHistorical")
            events.append(event)
            if n in ends:
                coordinates[n] = len(events)
    raw = wire.canonical(wire.encode(events))
    scope = dict(digest=wire.sha256(raw).hexdigest(),
                 ends=list(coordinates.values()), selected=coordinates[cut], entity="b",
                 valid_utc=utc, known_through=known.isoformat(),
                 clock=dict(version="birth-month-fixed-v1", switch_utc="2026-12-19T23:00:00+00:00",
                            before=60, after=60),
                 tz=label, calendar="gregorian", leap="feb28", budget=100)
    binding = dict(owner=pin.owner, raw_tip=pin.raw_tip, commit_tip=pin.commit_tip,
                   cut=cut, selected_raw_tip=selected_tip)
    return raw, dict(mode=fixed.MODE, scope=scope), binding


def derive(path, pin, cut, *, utc, known):
    """Fresh reply; None means no verified derivation, not age zero."""
    try:
        raw, authority, binding = _projection(path, pin, cut, utc=utc, known=known)
        return wire.canonical(dict(profile="parent-birth-month-commit-dev/1", commit=binding,
                                   reply=wire.parse(fixed.derive(raw, authority))))
    except (ValueError, TypeError, OverflowError, sqlite3.Error, OSError, KeyError):
        return None


def check(path, pin, cut, candidate, *, utc, known):
    """Verify same-profile content against independent current pins and query."""
    try:
        raw, authority, binding = _projection(path, pin, cut, utc=utc, known=known)
        offered = wire.exact(wire.parse(candidate), "profile commit reply")
        if (offered["profile"] != "parent-birth-month-commit-dev/1"
                or wire.canonical(offered["commit"]) != wire.canonical(binding)):
            return None
        reply = fixed.check(raw, authority, wire.canonical(offered["reply"]))
        if reply is None:
            return None
        return wire.canonical(dict(profile="parent-birth-month-commit-dev/1",
                                   commit=binding, reply=wire.parse(reply)))
    except (ValueError, TypeError, OverflowError, sqlite3.Error, OSError, KeyError,
            RecursionError):
        return None
