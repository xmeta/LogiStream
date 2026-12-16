"""Opt-in restart of the fixed two-role development fixture."""
from pathlib import Path
import sqlite3

from logistream.core.ledger import Ledger, parse, transition
from reproduction.hme_two_store_dev import TwoStore, _ATOMS, _ROLES


def resume(ledger, directory, *, tip, generation):
    """The trusted serial caller supplies the live tip and router generation."""
    if (type(ledger) is not Ledger or type(tip) is not str
            or type(generation) is not int or generation not in (1, 2)):
        raise ValueError("invalid trusted pins")
    _, rows, current = ledger.read(tip)
    if current != tip or any(r.raw not in _ATOMS.values() for r in rows):
        raise ValueError("not the fixed source")
    owner = TwoStore.__new__(TwoStore)
    owner.ledger, owner.generation = ledger, generation
    paths = tuple((Path(directory) / name).absolute()
                  for name in ("left.sqlite", "right.sqlite"))
    try:
        aliased = paths[0].samefile(paths[1])
    except OSError as exc:
        raise sqlite3.OperationalError("cannot identify existing shard files") from exc
    if aliased:
        raise ValueError("two distinct shard files required")
    db = []
    try:
        for shard, path in enumerate(paths):
            connection = sqlite3.connect(path.as_uri()
                                         + "?mode=rw", uri=True)
            db.append(connection)
            # Validate only the caller's current generation. Never copy an
            # older row to the new assignment.
            row = owner._state(connection)
            if row is None:
                continue
            role, cursor, prefix, encoded = row
            expected = _ROLES[(shard - generation + 1) % 2]
            if (role != expected or type(cursor) is not int
                    or not 1 <= cursor <= len(rows)
                    or prefix != owner._prefix(tip, cursor)):
                raise ValueError("inconsistent persisted cursor")
            events, active = [], {}
            for event in rows[:cursor]:
                transition(events, active, event)
            atom = parse(_ATOMS[role], "parent")
            expected_supports = tuple(sorted(i for i, value in active.items() if value == atom))
            if owner._supports(encoded, cursor) != expected_supports:
                raise ValueError("inconsistent persisted supports")
        owner.db = tuple(db)
        return owner
    except (ValueError, TypeError, sqlite3.Error):
        for connection in db:
            connection.close()
        raise
