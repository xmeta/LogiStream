"""Opt-in #99 current-publication read-view diagnostic for the finite store.

An answer is as of one SQLite read transaction, not at delivery. This adapter
does not authenticate callers, issue reusable authorization tokens, bind across
store owners/restarts or defend against direct database modification. The
caller supplies the trusted store path, raw tip and principal. The database and
body paths must identify the same existing store throughout the call.
"""
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
import re
import sqlite3

from logistream.core.ledger import GENESIS, Ledger, parse
from logistream.core.snapshot_txn import OPERATOR, Outcome, SnapshotStore


@dataclass(frozen=True)
class ReadView:
    tip: str
    epoch: int
    snapshot: str
    policy_seq: int
    query: tuple
    principal: str


@dataclass(frozen=True)
class FollowAnswer:
    outcome: Outcome
    view: ReadView | None = None


class _LedgerView:
    """Only the native read operation; no Ledger constructor or mutation API."""
    _load = Ledger._load

    def __init__(self, db):
        self.db = db


class _SnapshotView:
    """Compose the native read methods on one owned, read-only connection."""
    current = SnapshotStore.current
    _committed_manifest = SnapshotStore._committed_manifest
    _body = SnapshotStore._body
    _policy_seq = SnapshotStore._policy_seq
    _answer_in_view = SnapshotStore._answer_in_view

    def __init__(self, db, path):
        self.db = db
        self.ledger = _LedgerView(db)
        self.bodies = path.with_name(path.name + ".bodies")


@contextmanager
def _open_reader(path):
    # Do not construct SnapshotStore/Ledger (schema and WAL writes). Do not
    # resolve database symlinks separately from their associated body path.
    # SQLite's mode=ro is not a guarantee about all VFS/WAL sidecar activity.
    # If WAL cannot be opened read-only under the deployed conditions, abstain;
    # never fall back to a writable or immutable/nolock connection.
    options = {"uri": True, "isolation_level": None}
    if hasattr(sqlite3, "LEGACY_TRANSACTION_CONTROL"):
        options["autocommit"] = sqlite3.LEGACY_TRANSACTION_CONTROL
    # Python <3.12 has only legacy transaction control; isolation_level=None
    # prevents implicit Python-managed BEGIN in both cases.
    db = sqlite3.connect(path.as_uri() + "?mode=ro", **options)
    try:
        yield _SnapshotView(db, path)
    finally:
        db.close()


def _unknown(reason):
    # No positive support, pinned snapshot, or reusable view on abstention.
    return FollowAnswer(Outcome("UNKNOWN", reason))


def answer_current(path, text, *, tip, principal):
    """Open a new dedicated reader for every request; accept no old receipt.

    VERIFIED and NOT_IN_SNAPSHOT preserve the native Outcome in this read view.
    NOT_IN_SNAPSHOT is only a snapshot observation, not logical NONDERIVED.
    A changed raw tip/watermark is UNKNOWN, not an assertion about corrections.

    Only an existing, trusted filesystem path is accepted, not a caller's
    connection. A caller may have an active transaction or unconsumed SELECT;
    neither is adopted, reused, closed or rolled back by this function. The
    result is not permission to publish externally: authenticating principals
    and binding latest state to external publication are separate contracts.
    """
    if (type(tip) is not str or re.fullmatch(r"[0-9a-f]{64}", tip) is None
            or type(principal) is not str or not principal):
        return _unknown("invalid caller pin or principal")
    try:
        query = parse(text, "ancestor")
    except ValueError:
        return _unknown("invalid query")
    try:
        path = Path(path).absolute()
    except (TypeError, ValueError, OSError):
        return _unknown("invalid store path")

    try:
        with _open_reader(path) as store:
            # BEGIN itself does not pin a WAL read view; current() must be the
            # first database read. This connection has no prior statements.
            store.db.execute("BEGIN")
            try:
                return _read_in_view(store, query, tip, principal)
            finally:
                store.db.execute("ROLLBACK")
    except (sqlite3.Error, ValueError, OSError):
        return _unknown("fresh read view unavailable")


def _read_in_view(store, query, tip, principal):
    snapshot, epoch = store.current()
    if not snapshot:
        return _unknown("no published snapshot")
    manifest, reason = store._committed_manifest(snapshot)
    if manifest is None:
        return _unknown(reason or "unpublished version")

    # The manifest carries the verifier name but not its selection
    # generation. Even selecting the same name again must abstain.
    selections = store.db.execute(
        "SELECT seq, version FROM verifier ORDER BY seq").fetchall()
    if (selections != [(1, "replay-v1")]
            or manifest.get("verifier") != "replay-v1"
            or manifest.get("operator") != OPERATOR
            or manifest.get("checks") != {"replay": True}):
        return _unknown("unsupported verifier state")

    # Require a non-lagging raw cut. The native checker below also replays
    # the complete ledger against the caller's external tip, so matching
    # just the last row and manifest does not authenticate the raw history.
    tail = store.db.execute(
        "SELECT n, digest FROM events ORDER BY n DESC LIMIT 1").fetchone()
    watermark, raw_tip = tail if tail is not None else (0, GENESIS)
    if (type(manifest.get("watermark")) is not int
            or manifest["watermark"] != watermark
            or manifest.get("raw_tip") != raw_tip
            or raw_tip != tip):
        return _unknown("current raw cut not established")

    # New policy events are interpreted by the native visibility filter,
    # even without republishing. Bind to the observed policy sequence, not
    # merely the manifest's historical policy watermark.
    policy_seq = store._policy_seq()
    policy_watermark = manifest.get("policy_watermark")
    if (type(policy_watermark) is not int
            or not 0 <= policy_watermark <= policy_seq):
        return _unknown("policy history not established")

    outcome = store._answer_in_view(snapshot, query, tip, principal)
    if outcome.status not in ("VERIFIED", "NOT_IN_SNAPSHOT"):
        return _unknown(outcome.detail)
    if outcome.snapshot != snapshot:
        return _unknown("inconsistent native answer")
    return FollowAnswer(
        outcome, ReadView(tip, epoch, snapshot, policy_seq, query, principal))
