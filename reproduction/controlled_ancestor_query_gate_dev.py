"""Finite #77/#78 raw-question binding before a trusted local read.

This opt-in synthetic control deliberately supports only three exact frames
over names a..h. It is not a general natural-language parser, translator,
authentication mechanism, proof checker or LLM integration. It makes no
changes to the existing fact-only faithfulness/caller-IR contract. A caller
must supply an authentic local read-only callback and independently fixed
expected view. The untrusted candidate never receives a callback, evidence,
registration or operation authority.

The result binds the exact UTF-8 raw-question bytes, explicit language,
parser version and independently determined native query. A matching model
candidate is only a routing condition, not evidence or truth. A response must
match the independently fixed host view and target. Local results are as of
the trusted reader's own view, not permission or freshness at delivery. NOT_IN_SNAPSHOT is not a negation or a proof of nonderivation.
"""
from dataclasses import dataclass
from hashlib import sha256
import json
import re

from logistream.core.ledger import parse
from logistream.core.snapshot_txn import Outcome
from reproduction.snapshot_follow_view_dev import FollowAnswer, ReadView


PARSER_VERSION = "controlled-ancestor-question@1"
MAX_QUESTION_BYTES = 64
MAX_PROPOSAL_BYTES = 256

# No normalization, whitespace folding, transliteration or guessed language.
# Fullmatch enforces a single question, not a prefix with trailing commands.
_FRAMES = {
    "ir": re.compile(r"ancestor\(([a-h]),([a-h])\)"),
    "english": re.compile(r"Is ([a-h]) an ancestor of ([a-h])\?"),
    "japanese": re.compile(r"([a-h])は([a-h])の祖先ですか？"),
}


@dataclass(frozen=True)
class QuestionBinding:
    raw_sha256: str
    language: str
    parser_version: str
    query: tuple
    query_text: str


@dataclass(frozen=True, slots=True)
class ExpectedView:
    """Trusted host configuration, never derived from the model proposal."""
    tip: str
    epoch: int
    snapshot: str
    policy_seq: int
    principal: str


@dataclass(frozen=True)
class GateResult:
    status: str
    reason: str
    binding: QuestionBinding | None = None
    answer: FollowAnswer | None = None


def _utf8_bounded(text, ceiling):
    # Bound the character count before encoding so huge strings cannot
    # cause an unbounded temporary byte allocation. Built-ins only.
    if type(text) is not str or len(text) > ceiling:
        return None
    try:
        raw = text.encode("utf-8", "strict")
    except UnicodeEncodeError:
        return None
    return raw if len(raw) <= ceiling else None


def interpret_question(raw_question, language):
    """Return independently labelled query, or None for unsupported input."""
    if type(language) is not str or language not in _FRAMES:
        return None
    raw = _utf8_bounded(raw_question, MAX_QUESTION_BYTES)
    if raw is None:
        return None
    found = _FRAMES[language].fullmatch(raw_question)
    if found is None:
        return None
    text = "ancestor(%s,%s)" % found.groups()
    # Use the existing finite ledger parser, not a model or a new IR grammar.
    query = parse(text, "ancestor")
    return QuestionBinding(sha256(raw).hexdigest(), language,
                           PARSER_VERSION, query, text)


def _one_query(pairs):
    # Check the decoded key sequence before dict construction. Even duplicate
    # spellings represented with JSON escapes must not collapse silently.
    if len(pairs) != 1 or pairs[0][0] != "query":
        raise ValueError("expected a single query field")
    return {"query": pairs[0][1]}


def _reject_constant(_):
    raise ValueError("nonstandard JSON constant")


def _matching_candidate(proposal_json, binding):
    data = _utf8_bounded(proposal_json, MAX_PROPOSAL_BYTES)
    if data is None:
        return False
    # Decode the exact text, not a byte heuristic that accepts alternative
    # encodings or strips a BOM. Whitespace/escapes within strict JSON may
    # express the same exact ASCII value; no Unicode normalization occurs.
    try:
        proposal = json.loads(proposal_json, object_pairs_hook=_one_query,
                              parse_constant=_reject_constant)
    except (ValueError, RecursionError):
        return False
    return (type(proposal) is dict and len(proposal) == 1
            and type(proposal.get("query")) is str
            and proposal["query"] == binding.query_text)


def _validated_expected(expected_view):
    # Exact immutable host input only. Snapshot the validated scalar values
    # before calling the reader so a mutable/forged expected object cannot
    # change the intended view during dispatch.
    if type(expected_view) is not ExpectedView:
        return None
    try:
        tip, epoch, snapshot, policy_seq, principal = (
            expected_view.tip, expected_view.epoch, expected_view.snapshot,
            expected_view.policy_seq, expected_view.principal)
    except Exception:
        return None
    if (type(tip) is not str or not re.fullmatch(r"[0-9a-f]{64}", tip)
            or type(epoch) is not int or epoch < 1
            or type(snapshot) is not str or not re.fullmatch(r"[0-9a-f]{64}", snapshot)
            or type(policy_seq) is not int or policy_seq < 0
            or type(principal) is not str or not principal):
        return None
    return ExpectedView(tip, epoch, snapshot, policy_seq, principal)


def _checked_answer_status(answer, binding, expected):
    # This checks target and host-pinned view identity, NOT proof validity,
    # caller authorization, or currentness outside the actual read view.
    # Catch malformed same-class objects with missing fields; do not expose
    # their exception messages or compare/hash/convert foreign values.
    try:
        if type(answer) is not FollowAnswer or type(answer.outcome) is not Outcome:
            return None
        outcome, view = answer.outcome, answer.view
        status = outcome.status
        if (type(status) is not str or type(outcome.detail) is not str
                or type(outcome.snapshot) is not str):
            return None
        if status == "UNKNOWN":
            return status if outcome.snapshot == "" and view is None else None
        if (status not in ("VERIFIED", "NOT_IN_SNAPSHOT")
                or type(view) is not ReadView
                or type(view.tip) is not str or type(view.epoch) is not int
                or type(view.snapshot) is not str or type(view.policy_seq) is not int
                or type(view.principal) is not str
                or type(view.query) is not tuple or len(view.query) != 3
                or any(type(x) is not str for x in view.query)):
            return None
        if (view.tip != expected.tip or view.epoch != expected.epoch
                or view.snapshot != expected.snapshot
                or view.policy_seq != expected.policy_seq
                or view.principal != expected.principal
                or outcome.snapshot != expected.snapshot
                or view.query != binding.query):
            return None
    except Exception:
        return None
    return status


def answer_controlled(raw_question, *, language, proposal_json, expected_view, read_query):
    """Allow exactly one local read only after independent query agreement.

    ExpectedView is a mandatory independent host pin, not a model field.
    Fail closed on invalid view/question/proposal, reader failure/abstention,
    or an answer not stamped to the exact host view and canonical target.
    The trusted callback closes over its own store path/scope, and receives
    canonical query, pinned tip and principal only. No untrusted proposal
    may provide evidence, tip, principal, path or commands.
    """
    expected = _validated_expected(expected_view)
    if expected is None:
        return GateResult("UNKNOWN", "invalid expected local view")
    binding = interpret_question(raw_question, language)
    if binding is None:
        return GateResult("UNKNOWN", "unsupported controlled question")
    if not _matching_candidate(proposal_json, binding):
        return GateResult("UNKNOWN", "candidate does not match controlled question", binding)
    try:
        answer = read_query(binding.query_text, tip=expected.tip,
                            principal=expected.principal)
    except Exception:
        # No retries, no external operation, no untrusted exception message.
        return GateResult("UNKNOWN", "local reader unavailable", binding)
    status = _checked_answer_status(answer, binding, expected)
    if status == "UNKNOWN":
        return GateResult("UNKNOWN", "local reader abstained", binding)
    if status is None:
        return GateResult("UNKNOWN", "local answer not bound to controlled query and view", binding)
    return GateResult(status, "", binding, answer)
