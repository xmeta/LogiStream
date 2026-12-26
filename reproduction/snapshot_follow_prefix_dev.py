"""Opt-in finite #99 batch experiment with owned fresh-view raw replay reuse.

Only a trusted serial caller bound to one path/namespace and principal may
use one instance. Scope/principal labels guard mixing, not authentication.
The caller pins the trusted tip, path and associated body store. The result
is as of one owned SQLite read view, not an external authorization token or
freshness/delivery guarantee. This is not protection against path replacement,
forged DB/body, arbitrary in-process mutation or independent store identities.

Every call still executes the existing batch snapshot/verifier/raw-cut/policy/
body/visibility/answer logic in a new owned mode=ro connection and BEGIN.
Only checked raw replay state can survive a successful ROLLBACK AND close;
no connection, cursor, receipt, policy, body, answer or ReadView is retained.
All raw triples are fetched and compared again; only suffix JSON/chain hash/
transition work may be avoided. O(n) raw I/O, retention and copies remain.
No changes to native single/batch/VerifiedPrefixReplay behavior or defaults.
"""
from dataclasses import dataclass
from pathlib import Path
import re
import sqlite3

from logistream.core.ledger import GENESIS, MAX_EVENTS, parse
from reproduction import ledger_verified_prefix_dev as raw_prefix
from reproduction.snapshot_follow_batch_dev import MAX_BATCH, _read_many_in_view
from reproduction.snapshot_follow_view_dev import (
    FollowAnswer, ReadView, _open_reader, _unknown,
)


@dataclass(frozen=True)
class _Raw:
    rows: tuple
    events: tuple
    active: tuple
    tip: str


@dataclass(frozen=True)
class _Marker:
    epoch: int
    snapshot: str
    policy_seq: int
    watermark: int
    tip: str


@dataclass(frozen=True)
class _Saved:
    marker: _Marker
    raw: _Raw


def _replay_raw(db, tip, checked=None):
    """One native ordered SELECT, exact prefix, native apply; no DB ownership.

    A valid changed/shorter history is fully replayed from the same cursor's
    buffered rows. Native exception order and record/active outputs match
    Ledger._load(tip). This helper is private to an owned view; it does not
    import any caller-supplied evidence.
    """
    prefix = checked if checked is not None and checked.rows else None
    rows = []
    events, active, previous = [], {}, GENESIS

    def apply(row):
        nonlocal previous
        previous = raw_prefix._apply(row, events, active, previous)

    for n, payload, digest in db.execute("SELECT * FROM events ORDER BY n"):
        row = (n, payload, digest)
        if prefix is not None:
            if len(rows) < len(prefix.rows):
                if raw_prefix._same_row(prefix.rows[len(rows)], row):
                    rows.append(row)
                    continue
                # A mismatching entry invalidates the whole earlier cache.
                for buffered in rows:
                    apply(buffered)
            else:
                # All old triples have been observed, exactly, in this view.
                events, active, previous = (list(prefix.events),
                                            dict(prefix.active), prefix.tip)
            prefix = None
        apply(row)
        rows.append(row)

    if prefix is not None:
        if len(rows) == len(prefix.rows):
            events, active, previous = (prefix.events, dict(prefix.active), prefix.tip)
        else:
            # Do not inherit a suffix or active support from a longer view.
            for buffered in rows:
                apply(buffered)
    if previous != tip:
        raise ValueError("unexpected tip")

    # Native limits are enforced before appending each row by _apply.
    # Exact canonical input only is eligible for retention. Return fresh
    # Records even after a hit; no cached mutable Record object escapes.
    result = raw_prefix._copy_records(events), dict(active), previous
    staged = (_Raw(tuple(rows), tuple(events), tuple(active.items()), previous)
              if type(tip) is str and all(raw_prefix._exact_row(row) for row in rows)
              else None)
    return result, staged


def _pin(pointer, manifest, policy_seq, tip):
    # Metadata is captured from the original helper's actual calls, not
    # queried independently. Be conservative about retaining malformed state
    # without changing how the native batch classifies the current answer.
    if (type(pointer) is not tuple or len(pointer) != 2
            or type(pointer[0]) is not str or not re.fullmatch(r"[0-9a-f]{64}", pointer[0])
            or type(pointer[1]) is not int or pointer[1] < 1
            or type(manifest) is not dict
            or type(policy_seq) is not int or policy_seq < 0
            or type(tip) is not str or not re.fullmatch(r"[0-9a-f]{64}", tip)):
        return None
    watermark = manifest.get("watermark")
    if (type(watermark) is not int or not 0 <= watermark <= MAX_EVENTS
            or manifest.get("raw_tip") != tip):
        return None
    return _Marker(pointer[1], pointer[0], policy_seq, watermark, tip)


def _reusable(saved, marker):
    if saved is None or marker is None or saved.marker.policy_seq != marker.policy_seq:
        return None
    old = saved.marker
    if len(saved.raw.rows) != old.watermark or saved.raw.tip != old.tip:
        return None
    if marker.epoch == old.epoch:
        # Same publication generation must mean the same publication and cut.
        return saved.raw if marker == old else None
    # Only a strictly later different publication with a growing raw cut
    # can try a suffix. Exact comparison of ALL previous triples is still
    # mandatory in _replay_raw; marker equality is not a proof of raw bytes.
    if (marker.epoch > old.epoch and marker.snapshot != old.snapshot
            and marker.watermark > old.watermark and marker.tip != old.tip):
        return saved.raw
    return None


def _retainable_transition(saved, marker):
    # A normal same-length republish, policy change or valid earlier-version
    # rollback can get a full current replay, but never reuse the old cache.
    # On inconsistent generation regression or same-epoch changed publication
    # / raw pin, additionally decline to retain this call's state.
    if saved is None:
        return True
    old = saved.marker
    return (marker.epoch >= old.epoch and marker.watermark >= old.watermark
            and marker.policy_seq >= old.policy_seq
            and (marker.epoch != old.epoch
                 or (marker.snapshot, marker.watermark, marker.tip)
                 == (old.snapshot, old.watermark, old.tip)))


class _CapturedView:
    """Per-call composition; never retained. Original gate methods unchanged."""
    def __init__(self, native_view, saved):
        self._native = native_view
        self.db = native_view.db
        self._saved = saved
        self._pointer = self._manifest = self._policy = None
        self._marker = self._raw = None
        self._loads = 0
        # The batch calls only ledger._load(tip) once. Delegation below does
        # not mutate the native store, ledger, module or database object.
        # Expose the view's private load method without storing a self-cycle.

    @property
    def ledger(self):
        return self

    def current(self):
        self._pointer = self._native.current()
        return self._pointer

    def _committed_manifest(self, snapshot):
        result = self._native._committed_manifest(snapshot)
        self._manifest = result[0]
        return result

    def _policy_seq(self):
        self._policy = self._native._policy_seq()
        return self._policy

    def _body(self, digest):
        return self._native._body(digest)

    def _load(self, tip, version=None):
        self._loads += 1
        self._marker = self._raw = None
        if version is not None or self._loads != 1:
            # Not part of the fixed batch contract. Do the native operation,
            # do not attempt to retain from an unexpected extra/cut load.
            return self._native.ledger._load(tip, version)
        marker = _pin(self._pointer, self._manifest, self._policy, tip)
        result, staged = _replay_raw(self.db, tip, _reusable(self._saved, marker))
        if (marker is not None and staged is not None
                and len(staged.rows) == marker.watermark
                and _retainable_transition(self._saved, marker)):
            self._marker, self._raw = marker, staged
        return result

    def pending(self, queries, answers, principal):
        """Check exact stamp/status before allowing the new raw state to leave."""
        marker, raw = self._marker, self._raw
        if marker is None or raw is None or self._loads != 1 or len(queries) != len(answers):
            return None
        for query, answer in zip(queries, answers):
            if (type(answer) is not FollowAnswer
                    or answer.outcome.status not in ("VERIFIED", "NOT_IN_SNAPSHOT")
                    or answer.outcome.snapshot != marker.snapshot
                    or type(answer.view) is not ReadView
                    or answer.view != ReadView(marker.tip, marker.epoch, marker.snapshot,
                                               marker.policy_seq, query, principal)):
                return None
        return _Saved(marker, raw)


class OwnedVerifiedPrefixBatch:
    """One fixed trusted pathname, one scope and principal; serial calls only.

    No caller connection, receipt or resumable/imported state is accepted.
    Freeze ordinary str/native Path once (no arbitrary path-like callbacks);
    invalid paths defer otherwise valid queries, like the batch adapter.
    Label mismatch abstains without I/O. Invalid/UNKNOWN requests clear
    state, including a mixed invalid batch, and no cache is kept on an
    exceptional call. This is a separate opt-in development API.
    """
    def __init__(self, path, *, scope, principal):
        if (type(scope) is not str or not scope
                or type(principal) is not str or not principal):
            raise ValueError("nonempty exact scope and principal required")
        self._scope, self._principal = scope, principal
        self._path = None
        if type(path) is str or type(path) is type(Path()):
            try:
                self._path = Path(path).absolute()
            except (TypeError, ValueError, OSError):
                pass
        self._saved = None

    def answer_many(self, texts, *, tip, scope, principal):
        saved, self._saved = self._saved, None
        if type(texts) is not tuple or len(texts) > MAX_BATCH:
            raise ValueError("batch requires an exact tuple of at most 64 requests")
        if not texts:
            return ()
        if (type(tip) is not str or re.fullmatch(r"[0-9a-f]{64}", tip) is None
                or type(principal) is not str or not principal):
            return tuple(_unknown("invalid caller pin or principal") for _ in texts)
        if (type(scope) is not str or scope != self._scope
                or principal != self._principal):
            return tuple(_unknown("outside owned prefix scope") for _ in texts)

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

        if self._path is None:
            return defer("invalid store path")
        # Even mixed invalid input must not read or retain a prior prefix.
        all_valid = len(valid) == len(queries)
        if not all_valid:
            saved = None

        pending = None
        try:
            with _open_reader(self._path) as store:
                store.db.execute("BEGIN")
                try:
                    view = _CapturedView(store, saved)
                    answers = _read_many_in_view(view, valid, tip, principal)
                    if all_valid:
                        pending = view.pending(valid, answers, principal)
                finally:
                    store.db.execute("ROLLBACK")
            # Reaching here means both ROLLBACK and the owned context close
            # finished. No retained state is installed on either failure.
        except (sqlite3.Error, ValueError, OSError):
            return defer("fresh read view unavailable")
        result = scatter(answers)
        self._saved = pending
        return result
