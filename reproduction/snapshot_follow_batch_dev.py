"""Opt-in bounded batch read view for the finite #99 store (development only).

All valid requests share one owned read-only SQLite transaction and one pinned
publication; they are as of that read, not at delivery. The caller supplies
the trusted store path, raw tip and principal; this is not an authorization
token or proof of currentness across callers, stores, restarts or external
delivery. Same trust assumptions and finite native history/body bounds as
snapshot_follow_view_dev. No shared cache or new database schema/index.
"""
import json
from pathlib import Path
import re
import sqlite3

from logistream.core.ledger import GENESIS, parse
from logistream.core.snapshot_txn import OPERATOR, Outcome
from reproduction.snapshot_follow_view_dev import (
    FollowAnswer, ReadView, _open_reader, _unknown,
)


MAX_BATCH = 64


def answer_current_many(path, texts, *, tip, principal):
    """Return an ordered tuple, including duplicates and per-request errors.

    The exact tuple envelope has a separate finite cardinality bound; invalid
    envelope type/size raises ValueError without traversal or I/O. Empty input
    returns immediately. A malformed common pin precedes individual parsing,
    like answer_current; invalid individual requests never need a reader.
    A common read/setup/rollback failure defers every otherwise valid request,
    without evidence. No caller connection/cursor/transaction is accepted.
    A batch cannot promise the same observations as calls straddling a writer
    commit; the first pointer SELECT pins this call's read view.
    """
    if type(texts) is not tuple or len(texts) > MAX_BATCH:
        raise ValueError("batch requires an exact tuple of at most 64 requests")
    if not texts:
        return ()
    if (type(tip) is not str or re.fullmatch(r"[0-9a-f]{64}", tip) is None
            or type(principal) is not str or not principal):
        return tuple(_unknown("invalid caller pin or principal") for _ in texts)

    queries = []
    for text in texts:
        try:
            queries.append(parse(text, "ancestor"))
        except ValueError:
            queries.append(None)

    def scatter(valid_answers):
        answers = iter(valid_answers)
        return tuple(_unknown("invalid query") if query is None else next(answers)
                     for query in queries)

    valid = tuple(query for query in queries if query is not None)
    if not valid:
        return scatter(())

    def defer(reason):
        return scatter(_unknown(reason) for _ in valid)

    try:
        path = Path(path).absolute()
    except (TypeError, ValueError, OSError):
        return defer("invalid store path")

    try:
        with _open_reader(path) as store:
            # The same factory as the native single-view diagnostic owns the
            # connection. BEGIN itself is not the first read.
            store.db.execute("BEGIN")
            try:
                answers = _read_many_in_view(store, valid, tip, principal)
            finally:
                store.db.execute("ROLLBACK")
    except (sqlite3.Error, ValueError, OSError):
        return defer("fresh read view unavailable")
    return scatter(answers)


def _read_many_in_view(store, queries, tip, principal):
    """Prepare the single pinned view once; do not reuse across invocations."""
    def defer(reason):
        return tuple(_unknown(reason) for _ in queries)

    # First SELECT pins the read transaction's WAL snapshot, as in the
    # single-view adapter. The following gates retain that adapter's order.
    snapshot, epoch = store.current()
    if not snapshot:
        return defer("no published snapshot")
    manifest, reason = store._committed_manifest(snapshot)
    if manifest is None:
        return defer(reason or "unpublished version")

    selections = store.db.execute(
        "SELECT seq, version FROM verifier ORDER BY seq").fetchall()
    if (selections != [(1, "replay-v1")]
            or manifest.get("verifier") != "replay-v1"
            or manifest.get("operator") != OPERATOR
            or manifest.get("checks") != {"replay": True}):
        return defer("unsupported verifier state")

    tail = store.db.execute(
        "SELECT n, digest FROM events ORDER BY n DESC LIMIT 1").fetchone()
    watermark, raw_tip = tail if tail is not None else (0, GENESIS)
    if (type(manifest.get("watermark")) is not int
            or manifest["watermark"] != watermark
            or manifest.get("raw_tip") != raw_tip
            or raw_tip != tip):
        return defer("current raw cut not established")

    policy_seq = store._policy_seq()
    policy_watermark = manifest.get("policy_watermark")
    if (type(policy_watermark) is not int
            or not 0 <= policy_watermark <= policy_seq):
        return defer("policy history not established")

    # The single-view adapter asks the native answer routine to re-read the
    # manifest. In this same owned SQLite view the already checked manifest
    # is the same row; reuse it here only within this call.
    body = store._body(manifest["body"])
    if body is None:
        return defer("corrupt derived body; rebuild from raw")
    try:
        events, active, _ = store.ledger._load(tip)
    except ValueError:
        return defer("raw tip or history unavailable; retry on a fresh reader")

    # Native history-prefix check, including the empty raw cut.
    prefix = (GENESIS,) if watermark == 0 else store.db.execute(
        "SELECT digest FROM events WHERE n=?", (watermark,)).fetchone()
    if prefix != (manifest["raw_tip"],):
        return defer("raw history does not extend snapshot")
    withdrawn = {event.ref for event in events
                 if event.status in ("RETRACT", "EXPIRE")} - set(active)
    deleted, acl = set(), {}
    for kind, raw, value in store.db.execute(
            "SELECT kind, raw, value FROM policy ORDER BY seq"):
        if kind == "DELETE":
            deleted.add(raw)
        elif kind == "ACL":
            acl[raw] = value.split(",")
    hidden = deleted | {raw for raw, allowed in acl.items() if principal not in allowed}
    blocked = withdrawn | hidden

    # Parse the native content-addressed body once. Do not materialize a new
    # lookup index or inspect support for nonmatching rows; each request scans
    # the same facts in native order, taking the first match.
    facts = json.loads(body)["facts"]
    answers = []
    for query in queries:
        try:
            answers.append(_answer_prepared(facts, blocked, query, tip, epoch,
                                            snapshot, policy_seq, principal, watermark))
        except ValueError:
            # A malformed individual row encountered during this lookup has
            # the same outer ValueError abstention as the single adapter.
            # A forged body/DB is outside the native trust contract.
            answers.append(_unknown("fresh read view unavailable"))
    return tuple(answers)


def _answer_prepared(facts, blocked, query, tip, epoch, snapshot, policy_seq,
                     principal, watermark):
    # Preserve native first-match support and exact output detail. Absence in
    # a snapshot is not a proof of logical nonderivation.
    for fact, support in facts:
        if tuple(fact) == query:
            if set(support) & blocked:
                return _unknown("support withdrawn or not visible")
            outcome = Outcome("VERIFIED", ",".join(map(str, support)), snapshot)
            break
    else:
        outcome = Outcome("NOT_IN_SNAPSHOT", "absent at watermark %d" % watermark, snapshot)
    return FollowAnswer(outcome, ReadView(tip, epoch, snapshot, policy_seq, query, principal))
