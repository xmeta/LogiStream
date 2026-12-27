"""Opt-in finite A2 -> B2 host-local controlled answer flow.

This serial, non-reentrant control supports one raw controlled ancestor question.
The host, not either candidate, fixes the store handle, scope, subject and all
five expected view scalars. Callbacks must be distinct trusted host functions;
store/subject authentication, scope mapping, provenance of tip and genuinely
fresh local reads remain host responsibilities. This module proves neither
authority nor delivery-time currentness. No external model, SQLite, or I/O is
performed here. A successful call actually reads three times and obtains two
authoritative tips (A single, B fresh begin, B fresh accept).
"""
from dataclasses import dataclass
from hashlib import sha256
import re

from reproduction import controlled_ancestor_query_gate_dev as a
from reproduction import follow_answer_packet_dev as b


_DIGEST = re.compile(r"[0-9a-f]{64}")


@dataclass(frozen=True, slots=True)
class HostBinding:
    """Host configuration only; never constructed from a model proposal.

    store is an opaque host-local handle, not a path supplied by a candidate.
    These labels are not authentication, authorization, or evidence.
    """
    store: str
    scope: str
    principal: str
    expected_view: a.ExpectedView


def _digest(value):
    return type(value) is str and _DIGEST.fullmatch(value) is not None


def _label(value, limit):
    return (type(value) is str and len(value) <= limit and bool(value.strip())
            and len(value.encode("utf-8", "strict")) <= limit)


def _host_pin(host):
    if type(host) is not HostBinding:
        raise ValueError("host binding")
    store, scope, principal, expected = (
        host.store, host.scope, host.principal, host.expected_view)
    if (not _label(store, 256) or not _label(scope, 256)
            or not _label(principal, 128) or type(expected) is not a.ExpectedView):
        raise ValueError("host labels or expected view")
    tip, epoch, snapshot, seq, subject = (
        expected.tip, expected.epoch, expected.snapshot, expected.policy_seq,
        expected.principal)
    if (not _digest(tip) or not _digest(snapshot) or type(epoch) is not int
            or epoch < 1 or type(seq) is not int or seq < 0
            or type(subject) is not str or subject != principal):
        raise ValueError("host stamp")
    # Copy scalars before any callback; do not retain the caller's object.
    stamp = (tip, epoch, snapshot, seq, principal)
    return store, scope, principal, stamp


def _exact_query(q):
    return (type(q) is tuple and len(q) == 3
            and all(type(x) is str for x in q) and q[0] == "ancestor")


def _packet_is_bound(packet, raw_sha, stamp, query, row):
    if (type(packet) is not b.AsOfPacket or type(packet.status) is not str
            or packet.status != "AS_OF" or type(packet.question_sha) is not str
            or packet.question_sha != raw_sha or type(packet.tip) is not str
            or type(packet.epoch) is not int or type(packet.snapshot) is not str
            or type(packet.policy_seq) is not int
            or (packet.tip, packet.epoch, packet.snapshot, packet.policy_seq) != stamp[:4]
            or type(packet.rows) is not tuple or len(packet.rows) != 1):
        return False
    selected = packet.rows[0]
    if (type(selected) is not b.SelectedRow or not _exact_query(selected.query)
            or selected.query != query or type(selected.result) is not str
            or selected.result != row[2] or type(selected.template) is not str
            or type(selected.support_ids) is not tuple
            or any(type(x) is not int for x in selected.support_ids)
            or selected.support_ids != row[4]):
        return False
    template = (b.VERIFIED_TEMPLATE if row[2] == "VERIFIED" else b.ABSENT_TEMPLATE)
    return selected.template == template


def answer_flow(raw_question, *, language, proposal_json, host, read_query,
                trusted_tip, read_many, select_ids):
    """Return a native B2 AsOfPacket or Abstention; never expose A/Offer.

    Trusted callback interfaces (all independently supplied by the host):
      read_query(store, scope, text, *, tip, principal)
      trusted_tip(store, scope, *, principal)
      read_many(store, scope, texts, *, tip, principal)
    read_query must be the authentic local single reader; read_many must make
    a genuinely new owned K=1 read on each invocation. We cannot attest that
    callbacks honor these contracts. A valid changed authoritative tip still
    gets a fresh read; it cannot be adopted as the pinned A result.

    select_ids(candidate_ids) is the sole mock presentation callback. It gets
    only a tuple of opaque strings, not the token, raw question, pins, scope,
    support, or callbacks, and returns only selected IDs (a tuple). The host
    retains the token. This callable is not a security sandbox for arbitrary
    in-process code. Ordinary failures abort with UNKNOWN, no rows.
    """
    try:
        store, scope, principal, stamp = _host_pin(host)
        callbacks = (read_query, trusted_tip, read_many, select_ids)
        if (not all(callable(x) for x in callbacks)
                or any(x is y for i, x in enumerate(callbacks) for y in callbacks[i+1:])):
            return b.Abstention()

        def single(text, *, tip, principal):
            return read_query(store, scope, text, tip=tip, principal=principal)

        gate = a.answer_controlled(raw_question, language=language,
                                   proposal_json=proposal_json,
                                   expected_view=a.ExpectedView(*stamp),
                                   read_query=single)
        if (type(gate) is not a.GateResult or type(gate.status) is not str
                or gate.status not in ("VERIFIED", "NOT_IN_SNAPSHOT")
                or type(gate.binding) is not a.QuestionBinding
                or type(gate.reason) is not str or gate.reason != ""):
            return b.Abstention()
        binding = gate.binding
        raw_sha, query, text = binding.raw_sha256, binding.query, binding.query_text
        if (not _digest(raw_sha) or type(raw_question) is not str
                or raw_sha != sha256(raw_question.encode("utf-8", "strict")).hexdigest()
                or type(binding.language) is not str or binding.language != language
                or type(binding.parser_version) is not str
                or binding.parser_version != a.PARSER_VERSION
                or not _exact_query(query) or type(text) is not str
                or text != "ancestor(%s,%s)" % query[1:]):
            return b.Abstention()

        # Use the exact frozen B2 row validator (a finite integration
        # dependency), not A's weaker detail check. The returned tuple copies
        # the full primitive stamp, query, status, detail and parsed support.
        # Outcome.snapshot must match the view snapshot in B2._row.
        a_row = b._row(gate.answer, query, stamp[0], principal)
        if a_row[0] != stamp or a_row[2] != gate.status:
            return b.Abstention()

        texts = (text,)

        def tip_authority():
            return trusted_tip(store, scope, principal=principal)

        def fresh(requested, *, tip, principal):
            if (type(requested) is not tuple or len(requested) != 1
                    or type(requested[0]) is not str or requested != texts
                    or type(principal) is not str or principal != stamp[4]
                    or not _digest(tip)):
                raise ValueError("wrong local request binding")
            # Always call the separate actual fresh reader, never return
            # gate.answer or anything reconstructed from the earlier A result.
            seen = read_many(store, scope, requested, tip=tip, principal=principal)
            if type(seen) is not tuple or len(seen) != 1:
                raise ValueError("fresh answer envelope")
            new_row = b._row(seen[0], query, tip, principal)
            if tip != stamp[0] or new_row != a_row:
                raise ValueError("A-to-B evidence or view changed")
            # B2 independently validates the fresh output and compares begin
            # versus accept, in addition to our A-to-each-fresh equality.
            return seen

        session = b.FollowAnswerPacket(tip_authority, fresh)
        offer = session.begin(raw_sha, texts, subject=principal, scope=scope)
        if (type(offer) is not b.Offer or type(offer.token) is not object
                or type(offer.candidate_ids) is not tuple or len(offer.candidate_ids) != 1
                or type(offer.candidate_ids[0]) is not str):
            return b.Abstention()
        token = offer.token
        selected = select_ids(offer.candidate_ids)
        if type(selected) is not tuple:
            return b.Abstention()
        packet = session.accept(token, selected, raw_sha, texts,
                                subject=principal, scope=scope)
        if _packet_is_bound(packet, raw_sha, stamp, query, a_row):
            return packet
    except Exception:
        # No retry, cached answer, untrusted exception text, or partial packet.
        pass
    return b.Abstention()
