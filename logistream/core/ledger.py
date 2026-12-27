"""Finite parent/ancestor profile. Trusted caller pins the external tip."""
from dataclasses import dataclass
from hashlib import sha256
import json
import re
import sqlite3

from logistream.core.semantic_core import PreparedRules, Snapshot, ancestor_rules, atom, verify

DOMAIN = tuple("abcdefgh")
RULES = ancestor_rules(DOMAIN)
PREPARED = PreparedRules(RULES)
GENESIS = sha256(b"parents-v1/abcdefgh").hexdigest()
MAX_EVENTS = 128


def parse(text, predicate):
    if type(text) is not str or len(text.encode()) > 64:
        raise ValueError("frame limit")
    a = atom(text)
    if a[0] != predicate or not set(a[1:]).issubset(DOMAIN):
        raise ValueError("outside finite domain")
    return a


@dataclass(frozen=True)
class Record:
    raw: str
    source: str
    acquired: int
    status: str = "REPORTED"
    ref: int = 0


def _invalid_record_fields(fields):
    """Classify JSON argument-shape errors only after Record raises TypeError."""
    if type(fields) is dict:
        keys = fields.keys()
        return (not {"raw", "source", "acquired"} <= keys
                or not keys <= {"raw", "source", "acquired", "status", "ref"})
    return type(fields) in (list, str, int, float, bool, type(None))


def transition(events, active, record):
    if (len(events) >= MAX_EVENTS or type(record) is not Record or
            type(record.source) is not str or not record.source.strip() or
            len(record.source.encode()) > 128 or type(record.acquired) is not int or
            not 0 <= record.acquired < 2**63 or type(record.ref) is not int):
        raise ValueError("record limit or invalid provenance")
    fact = parse(record.raw, "parent")
    if record.status in ("REPORTED", "OBSERVED", "HYPOTHESIS", "REFUTED", "UNKNOWN"):
        if record.ref != 0:
            raise ValueError("unexpected reference")
    elif record.status in ("ADMIT", "RETRACT", "EXPIRE"):
        if not 1 <= record.ref <= len(events):
            raise ValueError("missing original")
        original = events[record.ref - 1]
        if original.raw != record.raw or original.status not in ("REPORTED", "OBSERVED"):
            raise ValueError("unsupported premise")
        if record.status == "ADMIT":
            if record.ref in active:
                raise ValueError("already active")
            active[record.ref] = fact
        else:
            if record.ref not in active:
                raise ValueError("inactive")
            del active[record.ref]
    else:
        raise ValueError("unsupported status")
    events.append(record)


def encode(previous, record):
    payload = json.dumps(vars(record), sort_keys=True, separators=(",", ":"))
    return payload, sha256((previous + payload).encode()).hexdigest()


class Ledger:
    """No implicit admission. Only a trusted caller may issue control records."""
    def __init__(self, path):
        self.db = sqlite3.connect(path)
        self.db.execute("CREATE TABLE IF NOT EXISTS events (n INTEGER PRIMARY KEY, payload TEXT, digest TEXT)")

    def close(self):
        self.db.close()

    def _load(self, tip, version=None):
        events, active, previous = [], {}, GENESIS
        historical = None
        if version is not None and (type(version) is not int or version < 0):
            raise ValueError("bad version")
        for n, payload, digest in self.db.execute("SELECT * FROM events ORDER BY n"):
            if n != len(events) + 1 or type(payload) is not str or len(payload) > 4096:
                raise ValueError("invalid history")
            fields = json.loads(payload)
            try:
                record = Record(**fields)
            except TypeError as exc:
                if _invalid_record_fields(fields):
                    raise ValueError("invalid record fields") from exc
                raise
            if encode(previous, record) != (payload, digest):
                raise ValueError("corrupt event")
            transition(events, active, record)
            previous = digest
            if n == version:
                historical = events.copy(), active.copy(), previous
        if previous != tip:
            raise ValueError("unexpected tip")
        if version is None:
            return events, active, previous
        if version == 0:
            return [], {}, GENESIS
        if historical is None:
            raise ValueError("missing history")
        return historical

    def append(self, tip, batch):
        if not 0 < len(batch) <= MAX_EVENTS:
            raise ValueError("batch size")
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            events, active, prev = self._load(tip)
            for record in batch:
                transition(events, active, record)
                payload, prev = encode(prev, record)
                self.db.execute("INSERT INTO events VALUES (?,?,?)", (len(events), payload, prev))
        return prev

    def read(self, tip, version=None):
        events, active, digest = self._load(tip, version)
        return Snapshot(len(events), frozenset(active.values()), RULES, PREPARED), tuple(events), digest


@dataclass(frozen=True)
class Answer:
    status: str
    tip: str
    identity: str
    query: tuple
    proof: tuple
    attempts: int
    checks: int
    depth: int

    def recheck(self, snap, tip, expected_text):
        """Caller supplies both the trusted snapshot/tip pair and requested text."""
        expected = parse(expected_text, "ancestor")
        return (type(tip) is str and re.fullmatch("[0-9a-f]{64}", tip) is not None
                and self.status == "VERIFIED" and self.tip == tip and self.query == expected
                and verify(snap, self.identity, expected, self.proof, 128))


def _validate_request(snap, tip, text, fuel, max_depth, max_checks):
    if any(type(x) is not int or x < 0 for x in (fuel, max_depth, max_checks)):
        raise ValueError("budgets must be nonnegative integers")
    if type(tip) is not str or not re.fullmatch("[0-9a-f]{64}", tip):
        raise ValueError("missing or invalid history pin")
    query = parse(text, "ancestor")
    if (snap.rules != RULES or any(a[0] != "parent" or not set(a[1:]) <= set(DOMAIN)
                                   for a in snap.facts)):
        raise ValueError("wrong schema")
    return query


def solve(snap, tip, text, rank=None, fuel=5000, max_depth=8, max_checks=72):
    """Positive candidates must pass the independent ground checker.
    Only an untruncated fixed point establishes NONDERIVED.
    """
    query = _validate_request(snap, tip, text, fuel, max_depth, max_checks)
    nodes = [(a, -1, ()) for a in sorted(snap.facts)]
    seen = {a: i for i, (a, _, _) in enumerate(nodes)}
    depths = [0] * len(nodes)
    order = list(range(len(RULES)))
    if rank is not None:
        order.sort(key=lambda i: rank(RULES[i]))
    attempts = checks = 0
    truncated = False

    def answer(status):
        proof = tuple(nodes) if status == "VERIFIED" else ()
        return Answer(status, tip, snap.identity, query, proof, attempts, checks, max(depths, default=0))

    while True:
        before = len(nodes)
        for i in order:
            head, body = RULES[i]
            if head in seen:
                continue
            if attempts >= fuel:
                return answer("UNKNOWN")
            attempts += 1
            if not all(a in seen for a in body):
                continue
            refs = tuple(seen[a] for a in body)
            depth = 1 + max(depths[j] for j in refs)
            if depth > max_depth:
                truncated = True
                continue
            if checks >= max_checks or len(nodes) >= 128:
                return answer("UNKNOWN")
            checks += 1
            candidate = (*nodes, (head, i, refs))
            if not verify(snap, snap.identity, head, candidate, 128):
                return answer("UNKNOWN")
            seen[head] = len(nodes)
            nodes.append(candidate[-1])
            depths.append(depth)
            if head == query:
                return answer("VERIFIED")
        if len(nodes) == before:
            return answer("UNKNOWN" if truncated else "NONDERIVED")
