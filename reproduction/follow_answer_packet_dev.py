"""Opt-in finite #99/#358/#78 downstream answer packet (development only).

A trusted serial, non-reentrant host binds the fixed store, scope, subject,
canonical finite queries and raw-question SHA-256 BEFORE the proposal. The
tip authority is a distinct trusted callback, not the proposer or reader.
The reader must actually perform answer_current_many on a new owned view
(or the existing equivalent owned prefix facade). This module cannot attest
that injected callbacks do so. Mock proposals contain only candidate IDs.
No raw/proof/free text crosses that interface. A token is a local object
identity, not authentication, a bearer credential or a serialized receipt.
All output remains host-local AS_OF; no external delivery/currentness claim.
"""
from dataclasses import dataclass
from itertools import count
import re

from logistream.core.ledger import MAX_EVENTS, parse
from logistream.core.snapshot_txn import Outcome
from reproduction.snapshot_follow_batch_dev import MAX_BATCH
from reproduction.snapshot_follow_view_dev import FollowAnswer, ReadView

_DIGEST = re.compile(r"[0-9a-f]{64}")
_SUPPORT = re.compile(r"[1-9][0-9]{0,2}(?:,[1-9][0-9]{0,2}){0,127}")
_ABSENT = re.compile(r"absent at watermark (0|[1-9][0-9]{0,2})")
_SERIAL = count(1)  # Process-local, no reuse by this module within a process.
VERIFIED_TEMPLATE = "Supported in the rechecked read view."
ABSENT_TEMPLATE = "Not in the rechecked snapshot; not a claim of falsity."


@dataclass(frozen=True)
class Offer:
    # The host retains token. Only candidate_ids are mock proposal inputs.
    token: object
    candidate_ids: tuple


@dataclass(frozen=True)
class SelectedRow:
    query: tuple
    result: str
    template: str
    support_ids: tuple


@dataclass(frozen=True)
class AsOfPacket:
    question_sha: str
    tip: str
    epoch: int
    snapshot: str
    policy_seq: int
    rows: tuple
    status: str = "AS_OF"


@dataclass(frozen=True)
class Abstention:
    status: str = "UNKNOWN"


def _digest(x):
    return type(x) is str and _DIGEST.fullmatch(x) is not None


def _label(x, limit):
    return (type(x) is str and bool(x.strip()) and
            len(x.encode("utf-8")) <= limit)


def _binding(question_sha, texts, subject, scope):
    if (not _digest(question_sha) or not _label(subject, 128)
            or not _label(scope, 256) or type(texts) is not tuple
            or not 1 <= len(texts) <= MAX_BATCH):
        raise ValueError("binding")
    queries = []
    for text in texts:
        if type(text) is not str:
            raise ValueError("query type")
        q = parse(text, "ancestor")
        if (type(q) is not tuple or len(q) != 3
                or any(type(v) is not str for v in q)
                or q[0] != "ancestor"
                or text != "ancestor(%s,%s)" % q[1:]):
            raise ValueError("canonical query")
        queries.append(q)
    if len(set(queries)) != len(queries):
        raise ValueError("duplicate query")
    return question_sha, texts, tuple(queries), subject, scope


def _row(answer, query, tip, subject):
    """Copy exact native data into immutable checked primitive tuples."""
    if (type(answer) is not FollowAnswer or type(answer.view) is not ReadView
            or type(answer.outcome) is not Outcome):
        raise ValueError("native type")
    v, o = answer.view, answer.outcome
    if (not _digest(v.tip) or v.tip != tip or not _digest(v.snapshot)
            or type(v.epoch) is not int or v.epoch < 1
            or type(v.policy_seq) is not int or v.policy_seq < 0
            or type(v.principal) is not str or v.principal != subject
            or type(v.query) is not tuple or len(v.query) != 3
            or any(type(x) is not str for x in v.query) or v.query != query
            or type(o.status) is not str or type(o.snapshot) is not str
            or o.snapshot != v.snapshot or type(o.detail) is not str):
        raise ValueError("stamp")
    if o.status == "VERIFIED":
        if len(o.detail) > MAX_EVENTS * 4 or not _SUPPORT.fullmatch(o.detail):
            raise ValueError("support syntax")
        support = tuple(int(x) for x in o.detail.split(","))
        if (any(not 1 <= x <= MAX_EVENTS for x in support)
                or support != tuple(sorted(set(support)))):
            raise ValueError("support ids")
    elif o.status == "NOT_IN_SNAPSHOT":
        if len(o.detail) > 32:
            raise ValueError("absence syntax")
        match = _ABSENT.fullmatch(o.detail)
        if match is None or int(match[1]) > MAX_EVENTS:
            raise ValueError("absence detail")
        support = ()
    else:
        raise ValueError("unestablished result")
    return ((v.tip, v.epoch, v.snapshot, v.policy_seq, v.principal),
            query, o.status, o.detail, support)


class FollowAnswerPacket:
    """One live offer; deliberate whole-batch fail-closed recheck.

    trusted_tip() returns the current authoritative tip for the bound store.
    read_many(texts, *, tip, principal) must make a fresh owned batch read.
    Host must select/authenticate subject and scope, map raw question to
    queries, and associate the mock proposal with the offer; the model
    cannot choose or supply these. No concurrency, reentrancy or restart.
    """

    def __init__(self, trusted_tip, read_many):
        if not callable(trusted_tip) or not callable(read_many) or trusted_tip is read_many:
            raise ValueError("separate trusted authorities required")
        self._tip = trusted_tip
        self._read = read_many
        self._waiting = None

    def _fresh(self, binding):
        _, texts, queries, subject, _ = binding
        tip = self._tip()
        if not _digest(tip):
            raise ValueError("trusted tip")
        answers = self._read(texts, tip=tip, principal=subject)
        if type(answers) is not tuple or len(answers) != len(queries):
            raise ValueError("answer envelope")
        rows = tuple(_row(a, q, tip, subject) for a, q in zip(answers, queries))
        if any(row[0] != rows[0][0] for row in rows):
            raise ValueError("mixed read views")
        # _row already parsed and bounded the canonical absence detail.
        # A single native view has one raw watermark. If a row states it,
        # every verified support must be at or before that cut. With only
        # VERIFIED rows, do not invent a watermark.
        watermarks = {int(_ABSENT.fullmatch(row[3])[1])
                      for row in rows if row[2] == "NOT_IN_SNAPSHOT"}
        if len(watermarks) > 1:
            raise ValueError("mixed watermarks")
        if watermarks:
            watermark = next(iter(watermarks))
            if any(source > watermark for row in rows
                   if row[2] == "VERIFIED" for source in row[4]):
                raise ValueError("support after watermark")
        return rows

    def begin(self, question_sha, texts, *, subject, scope):
        self._waiting = None  # superseding invalidates even if begin fails
        try:
            binding = _binding(question_sha, texts, subject, scope)
            rows = self._fresh(binding)
            token = object()
            serial = next(_SERIAL)
            ids = tuple("c%d.%d" % (serial, i) for i in range(len(rows)))
            self._waiting = (token, binding, rows, ids)
            return Offer(token, ids)
        except Exception:
            return None

    def accept(self, token, selected, question_sha, texts, *, subject, scope):
        saved = self._waiting
        self._waiting = None  # consume before any checks or callbacks
        if saved is None or token is not saved[0]:
            return Abstention()
        try:
            _, old_binding, old_rows, ids = saved
            binding = _binding(question_sha, texts, subject, scope)
            if binding != old_binding:
                return Abstention()
            if (type(selected) is not tuple or not 1 <= len(selected) <= len(ids)
                    or any(type(x) is not str for x in selected)
                    or any(x not in ids for x in selected)):
                return Abstention()
            positions = tuple(ids.index(x) for x in selected)
            if positions != tuple(sorted(set(positions))):
                return Abstention()
            new_rows = self._fresh(binding)  # ALL requested rows, not just selected
            if new_rows != old_rows:
                return Abstention()
            tip, epoch, snapshot, policy_seq, _ = new_rows[0][0]
            rows = tuple(
                SelectedRow(new_rows[i][1], new_rows[i][2],
                            VERIFIED_TEMPLATE if new_rows[i][2] == "VERIFIED"
                            else ABSENT_TEMPLATE, new_rows[i][4])
                for i in positions)
            return AsOfPacket(question_sha, tip, epoch, snapshot, policy_seq, rows)
        except Exception:
            return Abstention()
