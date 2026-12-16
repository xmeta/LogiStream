"""Fixed two-store HME routing diagnostic, not a general router."""
from pathlib import Path
import json
import sqlite3

from logistream.core.ledger import GENESIS, Ledger, Record, parse, solve, transition
from logistream.experiments.hme_gate import Address, Kind, Version, read_plan, write_target


_ROLES = ("forward", "reverse")
_ATOMS = {"forward": "parent(a,b)", "reverse": "parent(b,a)"}
_QUERIES = {"forward": "ancestor(a,b)", "reverse": "ancestor(b,a)"}


class TwoStore:
    """One cooperative owner; two separate derived SQLite files, one Ledger."""

    def __init__(self, ledger, directory):
        if type(ledger) is not Ledger:
            raise TypeError("fixed source Ledger")
        directory = Path(directory)
        paths = [directory / name for name in ("left.sqlite", "right.sqlite")]
        directory.mkdir(exist_ok=False)
        self.db = tuple(sqlite3.connect(path) for path in paths)
        self.ledger = ledger
        self.generation = 1
        for connection in self.db:
            with connection:
                connection.execute(
                    "CREATE TABLE projection (generation INTEGER PRIMARY KEY, "
                    "role TEXT NOT NULL, position INTEGER NOT NULL, "
                    "raw_prefix TEXT NOT NULL, supports TEXT NOT NULL)"
                )

    def close(self):
        for connection in self.db:
            connection.close()

    def switch(self):
        if self.generation != 1:
            raise ValueError("exactly one fixed remap")
        self.generation = 2

    def shard(self, role):
        return (_ROLES.index(role) + self.generation - 1) % 2

    def _address(self, role, tip, end):
        return Address(Version(tip, "parents-v1", "router-" + str(self.generation),
                               "no-model", "fixed-two-store", end),
                       Kind.FACT, "ancestor", ("a", "b"), role)

    def _state(self, connection):
        return connection.execute(
            "SELECT role, position, raw_prefix, supports FROM projection WHERE generation=?",
            (self.generation,),
        ).fetchone()

    @staticmethod
    def _supports(value, end):
        """Decode only the encoder's flat positive-integer list, never nested JSON."""
        width = len(str(end))
        if (type(value) is not str or not 2 <= len(value) <= 2 + end * (width + 2)
                or not value.startswith("[") or not value.endswith("]")):
            raise ValueError("invalid candidate supports")
        if value == "[]":
            return ()
        parts = value[1:-1].split(", ")
        if len(parts) > end or any(
                not 1 <= len(item) <= width or item[0] == "0"
                or not item.isascii() or not item.isdecimal() for item in parts):
            raise ValueError("invalid candidate supports")
        parsed = tuple(int(item) for item in parts)
        if parsed[-1] > end or any(a >= b for a, b in zip(parsed, parsed[1:])):
            raise ValueError("invalid candidate supports")
        return parsed

    def _prefix(self, tip, position):
        return GENESIS if position == 0 else self.ledger.read(tip, version=position)[2]

    def _candidate(self, connection, role, tip, end, strict_supports):
        row = self._state(connection)
        if row is None or row[:3] != (role, end, tip):
            return None
        supports = self._supports(row[3], end)
        return supports if supports and supports == strict_supports else None

    def deliver(self, tip, key, shard, position, record):
        if (type(key) is not Address or key.role not in _ROLES
                or type(shard) is not int or shard != self.shard(key.role)
                or type(position) is not int or position < 1 or type(record) is not Record
                or type(record.raw) is not str or type(record.source) is not str
                or type(record.acquired) is not int or type(record.ref) is not int
                or type(record.status) is not str):
            return "rejected"
        try:
            _, history, actual = self.ledger.read(tip)
            if (position > len(history) or history[position-1] != record
                    or any(row.raw not in _ATOMS.values() for row in history)):
                return "rejected"
            expected = self._address(key.role, actual, len(history))
            if key != expected:
                return "rejected"
            # Only a canonical admission for this role is submitted as a
            # candidate write. The raw report and control rows still advance
            # ordered replay, not the admission of a new candidate.
            canonical = history[position-1]
            if (canonical.raw == _ATOMS[key.role] and canonical.status == "ADMIT"
                    and write_target(key, expected.version, admitted=True) != expected):
                return "rejected"
            connection = self.db[shard]
            with connection:
                row = self._state(connection)
                if row is not None and row[0] != key.role:
                    return "rejected"
                applied = 0 if row is None else row[1]
                if row is not None and (type(applied) is not int or not 1 <= applied <= len(history)
                                        or row[2] != self._prefix(actual, applied)):
                    return "rejected"
                supports = () if row is None else self._supports(row[3], applied)
                if position <= applied:
                    return "duplicate"
                if position != applied + 1:
                    return "gap"
                chosen = set(supports)
                record = history[position-1]
                if record.raw == _ATOMS[key.role]:
                    if record.status == "ADMIT":
                        chosen.add(record.ref)
                    elif record.status in ("RETRACT", "EXPIRE"):
                        chosen.discard(record.ref)
                connection.execute(
                    "INSERT OR REPLACE INTO projection VALUES (?, ?, ?, ?, ?)",
                    (self.generation, key.role, position, self._prefix(actual, position),
                     json.dumps(sorted(chosen))),
                )
            return "applied"
        except (ValueError, TypeError, sqlite3.Error):
            return "rejected"

    def key(self, tip, role):
        _, history, actual = self.ledger.read(tip)
        return self._address(role, actual, len(history))

    def read(self, tip, key, *, allowed, budget):
        """(exact status, candidate actually used, exact supports)."""
        if (allowed is not True or type(budget) is not int or budget < 1
                or type(key) is not Address or key.role not in _ROLES):
            return "UNKNOWN", False, ()
        try:
            snap, history, actual = self.ledger.read(tip)
            if any(record.raw not in _ATOMS.values() for record in history):
                return "UNKNOWN", False, ()
            expected = self._address(key.role, actual, len(history))
            if key != expected or not read_plan(key, expected.version, None,
                                                allowed=allowed, budget=budget):
                return "UNKNOWN", False, ()
            text = _QUERIES[key.role]
            exact = solve(snap, actual, text)
            if exact.status != "VERIFIED":
                return exact.status, False, ()
            if not exact.recheck(snap, actual, text):
                return "UNKNOWN", False, ()
            events, active = [], {}
            for r in history:
                transition(events, active, r)
            atom = parse(_ATOMS[key.role], "parent")
            supports = tuple(sorted(i for i, value in active.items() if value == atom))
        except (ValueError, TypeError, sqlite3.Error):
            return "UNKNOWN", False, ()
        if budget < 2:
            return "VERIFIED", False, supports
        try:
            candidate = self._candidate(self.db[self.shard(key.role)], key.role,
                                        actual, len(history), supports)
        except (ValueError, TypeError, sqlite3.Error):
            candidate = None
        plan = read_plan(key, expected.version, expected if candidate is not None else None,
                         allowed=allowed, budget=budget)
        if candidate is not None and plan == (key.kind.value, "exact"):
            return "VERIFIED", True, candidate
        return "VERIFIED", False, supports
