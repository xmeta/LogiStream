"""Opt-in atomic finite controlled-claim bundle; a synthetic A2/B2 control.

The trusted serial host fixes one store/scope/principal/view for the whole
ordered tuple (1..64 distinct controlled queries). A2 independently checks
every raw question and proposal before any read. Three observations are
mandatory on an accepted path: t0 whole batch, B2 begin fresh whole batch,
B2 accept fresh whole batch. A callback must actually perform the existing
owned batch read at each invocation; this wrapper cannot attest that.
An accepted result is host-local AS_OF, not delivery-time currentness or
authentication. NOT_IN_SNAPSHOT is not falsity. No general NL or LLM claim.
"""
from dataclasses import dataclass
from hashlib import sha256
import json

from reproduction import controlled_ancestor_query_gate_dev as a
from reproduction import follow_answer_packet_dev as b
from reproduction.snapshot_follow_batch_dev import MAX_BATCH

GROUP_VERSION = "controlled-ancestor-atomic-bundle@1"


@dataclass(frozen=True, slots=True)
class HostBinding:
    store: str
    scope: str
    principal: str
    expected_view: a.ExpectedView


@dataclass(frozen=True, slots=True)
class RawBinding:
    ordinal: int
    raw_sha256: str
    language: str
    parser_version: str
    query: tuple
    query_text: str


@dataclass(frozen=True, slots=True)
class BoundRow:
    binding: RawBinding
    result: str
    template: str
    support_ids: tuple


@dataclass(frozen=True, slots=True)
class BundlePacket:
    group_sha256: str
    tip: str
    epoch: int
    snapshot: str
    policy_seq: int
    rows: tuple
    status: str = "AS_OF"


def _label(x, cap):
    return (type(x) is str and len(x) <= cap and bool(x.strip())
            and len(x.encode("utf-8", "strict")) <= cap)


def _host_pin(host):
    if type(host) is not HostBinding:
        raise ValueError("host")
    store, scope, principal = host.store, host.scope, host.principal
    expected = a._validated_expected(host.expected_view)
    if (not _label(store, 256) or not _label(scope, 256)
            or not _label(principal, 128) or expected is None
            or expected.principal != principal):
        raise ValueError("host pin")
    return store, scope, principal, expected


def _prepare(claims):
    if type(claims) is not tuple or not 1 <= len(claims) <= MAX_BATCH:
        raise ValueError("claim envelope")
    bindings = []
    queries = set()
    for ordinal, item in enumerate(claims):
        # There are exactly three fields: raw, explicit language, proposal.
        # Per-row host configuration is not a supported input.
        if type(item) is not tuple or len(item) != 3:
            raise ValueError("claim shape")
        raw, language, proposal = item
        bound = a.interpret_question(raw, language)
        if (bound is None or not a._matching_candidate(proposal, bound)
                or bound.query in queries):
            raise ValueError("claim not independently bound or duplicate query")
        queries.add(bound.query)
        bindings.append(RawBinding(ordinal, bound.raw_sha256, bound.language,
                                   bound.parser_version, bound.query,
                                   bound.query_text))
    bindings = tuple(bindings)
    # Canonical ASCII JSON of a fixed typed array, explicit domain and ordinal.
    # No arbitrary host/model digest and no ambiguous concatenation.
    frame = [GROUP_VERSION, [[x.ordinal, x.raw_sha256, x.language,
                              x.parser_version, x.query_text] for x in bindings]]
    group_sha = sha256(json.dumps(frame, ensure_ascii=True,
                                  separators=(",", ":")).encode("ascii")).hexdigest()
    return bindings, group_sha


def _checked_rows(answers, bindings, expected):
    if type(answers) is not tuple or len(answers) != len(bindings):
        raise ValueError("answer envelope")
    stamp = (expected.tip, expected.epoch, expected.snapshot,
             expected.policy_seq, expected.principal)
    rows = []
    for answer, bound in zip(answers, bindings):
        status = a._checked_answer_status(answer, bound, expected)
        if status not in ("VERIFIED", "NOT_IN_SNAPSHOT"):
            raise ValueError("A2 status or pin mismatch")
        row = b._row(answer, bound.query, expected.tip, expected.principal)
        if row[0] != stamp or row[2] != status:
            raise ValueError("B2 row mismatch")
        rows.append(row)
    # Match the fixed B2 cross-row watermark invariant at t0 too. _row
    # already validates syntax/bounds. All-positive cut remains unknown.
    cuts = {int(r[3][len("absent at watermark "):]) for r in rows
            if r[2] == "NOT_IN_SNAPSHOT"}
    if len(cuts) > 1 or (cuts and any(x > next(iter(cuts))
                                      for r in rows for x in r[4])):
        raise ValueError("incoherent raw cut")
    return tuple(rows)


def _positions(selected, ids):
    if (type(selected) is not tuple or not 1 <= len(selected) <= len(ids)
            or any(type(x) is not str or x not in ids for x in selected)):
        raise ValueError("selection")
    p = tuple(ids.index(x) for x in selected)
    if p != tuple(sorted(set(p))):
        raise ValueError("selection order")
    return p


def _packet(packet, group_sha, expected, bindings, rows, positions):
    if (type(packet) is not b.AsOfPacket or type(packet.status) is not str
            or packet.status != "AS_OF"
            or type(packet.question_sha) is not str or packet.question_sha != group_sha
            or type(packet.tip) is not str or type(packet.epoch) is not int
            or type(packet.snapshot) is not str or type(packet.policy_seq) is not int
            or (packet.tip, packet.epoch, packet.snapshot, packet.policy_seq) !=
            (expected.tip, expected.epoch, expected.snapshot, expected.policy_seq)
            or type(packet.rows) is not tuple or len(packet.rows) != len(positions)):
        raise ValueError("packet view/group")
    selected = []
    for actual, pos in zip(packet.rows, positions):
        row, bound = rows[pos], bindings[pos]
        template = b.VERIFIED_TEMPLATE if row[2] == "VERIFIED" else b.ABSENT_TEMPLATE
        if (type(actual) is not b.SelectedRow or type(actual.query) is not tuple
                or len(actual.query) != 3 or any(type(x) is not str for x in actual.query)
                or actual.query != bound.query or type(actual.result) is not str
                or actual.result != row[2] or type(actual.template) is not str
                or actual.template != template or type(actual.support_ids) is not tuple
                or any(type(x) is not int for x in actual.support_ids)
                or actual.support_ids != row[4]):
            raise ValueError("packet row")
        selected.append(BoundRow(bound, row[2], template, row[4]))
    return BundlePacket(group_sha, expected.tip, expected.epoch,
                        expected.snapshot, expected.policy_seq, tuple(selected))


def answer_bundle(claims, *, host, read_many, trusted_tip, select_ids):
    """One atomic group; only selected rows are exported on whole success.

    read_many(store, scope, texts, *, tip, principal) must invoke a fresh
    owned native batch for the WHOLE exact ordered query tuple each time.
    trusted_tip(store, scope, *, principal) is a separate trusted authority.
    Only candidate ID strings reach select_ids. Token and raw/proof/stamps
    stay in the trusted host; this is not an in-process security sandbox.
    Ordinary failures abstain without partial rows, error text or retry.
    """
    try:
        store, scope, subject, expected = _host_pin(host)
        callbacks = (read_many, trusted_tip, select_ids)
        if (not all(callable(x) for x in callbacks)
                or any(x is y for i, x in enumerate(callbacks) for y in callbacks[i+1:])):
            return b.Abstention()
        bindings, group_sha = _prepare(claims)
        texts = tuple(x.query_text for x in bindings)
        rows = _checked_rows(read_many(store, scope, texts,
                                       tip=expected.tip, principal=subject),
                             bindings, expected)

        def authority():
            return trusted_tip(store, scope, principal=subject)

        def fresh(requested, *, tip, principal):
            if (type(requested) is not tuple or len(requested) != len(texts)
                    or any(type(x) is not str for x in requested) or requested != texts
                    or type(principal) is not str or principal != subject
                    or not b._digest(tip)):
                raise ValueError("fresh binding")
            # Even a different valid tip must reach the separate actual reader;
            # it cannot be adopted as the pinned t0 group.
            seen = read_many(store, scope, requested, tip=tip, principal=principal)
            if tip != expected.tip or _checked_rows(seen, bindings, expected) != rows:
                raise ValueError("fresh evidence changed")
            return seen

        session = b.FollowAnswerPacket(authority, fresh)
        offer = session.begin(group_sha, texts, subject=subject, scope=scope)
        if (type(offer) is not b.Offer or type(offer.token) is not object
                or type(offer.candidate_ids) is not tuple
                or len(offer.candidate_ids) != len(texts)
                or any(type(x) is not str for x in offer.candidate_ids)
                or len(set(offer.candidate_ids)) != len(texts)):
            return b.Abstention()
        selected = select_ids(offer.candidate_ids)
        result = session.accept(offer.token, selected, group_sha, texts,
                                subject=subject, scope=scope)
        positions = _positions(selected, offer.candidate_ids)
        return _packet(result, group_sha, expected, bindings, rows, positions)
    except Exception:
        return b.Abstention()
