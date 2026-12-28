"""Opt-in, process-local checked prefix for the finite native Ledger profile.

A hit avoids decoding/hash/transition only, not re-reading any raw triple.
The supplied tip is still the trusted caller's current tip. Every invocation
uses one ordered SELECT in that invocation's current read view. This is not
a trusted tip source, authorization, identity issuance, published-answer
cache, manifest/verifier check, or protection against forged caller pins.
Existing callers must still do all current ACL/DELETE/retraction/publication
checks in their own view. No production integration or implicit admission.

One serial instance, exact nonempty caller scope, one retained prefix bound
to the ledger and connection objects. No concurrent mutation, persistent
state, receipt import, or transaction ownership. An active caller transaction
gets native-equivalent full replay and is never retained. Connection/view
lifetime remains the caller's responsibility. Scope is not authentication.

An outstanding implicit cursor may pin an old SQLite read view even with
in_transaction False; no fresh/current-at-delivery guarantee. Existing
Snapshot/Batch owns BEGIN and fresh connection; this implementation neither
retains active transactions nor shares a prefix across connections, so it
does not accelerate those existing paths.
"""
from dataclasses import dataclass

from logistream.core import ledger as native


@dataclass(frozen=True)
class _Prefix:
    owner: object
    db: object
    rows: tuple
    events: tuple
    active: tuple
    tip: str


def _exact_row(row):
    # On the SQLite native schema n is INTEGER PRIMARY KEY and the other
    # values are native strings. Do not admit any permissively equal foreign
    # values into the retained prefix.
    return (type(row[0]) is int and type(row[1]) is str
            and type(row[2]) is str)


def _same_row(checked, current):
    # checked is this instance's private, previously verified exact row.
    # For exact strings equality is exact Unicode content, hence exact UTF-8
    # bytes; valid native canonical payloads/digests are ASCII. No rehash
    # shortcut based only on a row count, ordinal or tail digest.
    return _exact_row(current) and checked == current


def _apply(row, events, active, previous):
    # Same row gates and order as Ledger._load; reuse its native Record,
    # encode (canonical payload + chain SHA) and transition, not a new oracle.
    n, payload, digest = row
    if n != len(events) + 1 or type(payload) is not str or len(payload) > 4096:
        raise ValueError("invalid history")
    fields = native.json.loads(payload)
    try:
        record = native.Record(**fields)
    except TypeError as exc:
        if native._invalid_record_fields(fields):
            raise ValueError("invalid record fields") from exc
        raise
    if native.encode(previous, record) != (payload, digest):
        raise ValueError("corrupt event")
    native.transition(events, active, record)
    return digest


def _copy_records(events):
    # Return fresh Record objects. Even deliberate object.__setattr__ on a
    # returned frozen Record must not poison the retained internal prefix.
    # All validated record fields are immutable JSON scalars. No deep string
    # copy; output construction remains O(history) Python objects.
    return [native.Record(e.raw, e.source, e.acquired, e.status, e.ref)
            for e in events]


class VerifiedPrefixReplay:
    def __init__(self, *, scope):
        if type(scope) is not str or not scope:
            raise ValueError("nonempty exact scope required")
        self._scope = scope
        self._prefix = None

    def load(self, ledger, tip, version=None, *, scope):
        """Return native (events, active, digest); no new DB operations.

        Keep no caller-owned cursor/transaction across calls. A suffix hit
        requires all previously checked rows in this fresh SELECT, exact and
        ordered. Any mismatch or shrink rebuilds from the same SELECT's
        buffered rows; no second read view. Errors discard retained state.
        Historical loads at/inside the prefix replay fully; a later version
        can be captured in the suffix, but current tip must still validate.
        """
        saved, self._prefix = self._prefix, None
        if version is not None and (type(version) is not int or version < 0):
            raise ValueError("bad version")
        db = ledger.db
        retain = (type(scope) is str and scope == self._scope
                  and type(tip) is str
                  and getattr(db, "in_transaction", True) is False)
        prefix = None
        if (retain and saved is not None and saved.owner is ledger
                and saved.db is db and saved.rows
                and (version is None or version > len(saved.rows))):
            prefix = saved

        rows = []
        events, active, previous = [], {}, native.GENESIS
        historical = None

        def apply(row):
            nonlocal previous, historical
            previous = _apply(row, events, active, previous)
            if row[0] == version:
                historical = events.copy(), active.copy(), previous

        for n, payload, digest in db.execute("SELECT * FROM events ORDER BY n"):
            row = (n, payload, digest)
            if prefix is not None:
                if len(rows) < len(prefix.rows):
                    if _same_row(prefix.rows[len(rows)], row):
                        rows.append(row)
                        continue
                    # Only earlier identical rows were buffered. Replay them
                    # now before the first mismatching row, preserving native
                    # failure order and avoiding a second SELECT.
                    for buffered in rows:
                        apply(buffered)
                else:
                    # All prefix rows checked in this read view; first suffix.
                    events, active, previous = (list(prefix.events),
                                                dict(prefix.active), prefix.tip)
                prefix = None
            apply(row)
            # Append only after native validation, including MAX_EVENTS.
            rows.append(row)

        if prefix is not None:
            if len(rows) == len(prefix.rows):
                # Same raw prefix and no suffix. Return copies below; cache
                # is not trusted until the external current tip matches.
                events, active, previous = (prefix.events, dict(prefix.active),
                                            prefix.tip)
            else:
                # SELECT ended before the entire old prefix: rebuild from
                # exactly this shorter view's already buffered rows.
                for buffered in rows:
                    apply(buffered)
        if previous != tip:
            raise ValueError("unexpected tip")
        if version is None:
            selected = events, active, previous
        elif version == 0:
            selected = [], {}, native.GENESIS
        elif historical is None:
            raise ValueError("missing history")
        else:
            selected = historical

        # Construct output before exposing any state from this successful
        # call. Do not cache permissive non-exact rows or an active caller
        # transaction. Valid native histories have at most MAX_EVENTS rows,
        # payload <=4096 ASCII bytes and one 64-character digest per row.
        output = _copy_records(selected[0]), dict(selected[1]), selected[2]
        if retain and all(_exact_row(row) for row in rows):
            self._prefix = _Prefix(ledger, db, tuple(rows), tuple(events),
                                   tuple(active.items()), previous)
        return output
