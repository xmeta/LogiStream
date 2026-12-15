"""In-process, synthetic-only #69 preflight. Never a performance or worker receipt."""
from dataclasses import dataclass, field, fields, replace
from hashlib import sha256
from secrets import token_hex
from types import SimpleNamespace

from logistream.core.proof_tasks import Task
from logistream.core.semantic_core import Snapshot, valid
from reproduction.horn_attempt_binding_dev import attempt_binding
from reproduction.horn_budget_followup import adapt
from reproduction.horn_budget_solver import Meter, Query, Stop
from reproduction.horn_guided_original_dev import GuidedOriginalResult, run_fixed_guidance_original
from reproduction.horn_indexed_original_dev import IndexedResult, run_horn_original_arm
from reproduction.horn_original_check import check_original, check_original_symbolic_cut

ARMS = ("whole", "cone", "suspended", "guided_policy")
LAYERS = ((False, False), (False, True), (True, False), (True, True))
PRE_SCORE = "direct_pre_score"
FALLBACK = "direct_after_abstention"
GUIDED = "guided"


@dataclass(frozen=True)
class Case:
    snapshot: Snapshot
    goal: tuple

    @property
    def layer(self):
        return bool(self.snapshot.rules), self.goal in self.snapshot.facts


def _parent_ids(c):
    atoms = set(c.snapshot.facts)
    atoms.add(c.goal)
    for head, body in c.snapshot.rules:
        atoms.add(head)
        atoms.update(body)
    return {atom: i for i, atom in enumerate(sorted(atoms))}


def _parent_query(c, ids=None):
    """Reconstruct the original query independently of the launch converter."""
    if ids is None:
        ids = _parent_ids(c)
    return Query(frozenset(ids[a] for a in c.snapshot.facts),
                 tuple((ids[h], tuple(ids[a] for a in b)) for h, b in c.snapshot.rules),
                 ids[c.goal])


def _same_query(actual, expected):
    if (type(actual) is not Query or type(actual.goal) is not int
            or type(actual.facts) is not frozenset or type(actual.rules) is not tuple
            or any(type(a) is not int for a in actual.facts)):
        return False
    for rule in actual.rules:
        if (type(rule) is not tuple or len(rule) != 2 or type(rule[0]) is not int
                or type(rule[1]) is not tuple or any(type(a) is not int for a in rule[1])):
            return False
    return actual == expected


@dataclass(frozen=True)
class Call:
    binding: str
    route: str
    cap: int
    original: Case | Query
    result: IndexedResult | GuidedOriginalResult


@dataclass(frozen=True)
class Row:
    binding: str
    calls: tuple[Call, ...]

    @property
    def result(self):
        """Terminal result only; the initial call retains its own stop reason."""
        return self.calls[-1].result

    @property
    def used(self):
        """Arm ticks across all calls, excluding parent overhead."""
        return sum(call.result.used for call in self.calls)


@dataclass(frozen=True)
class Slot:
    """Prebound offer and its local outcome, not a worker receipt.

    Inspect after run() returns or raises. EXCEPTION retains only calls that
    returned, for diagnosis; these do not certify a result or the total cost.
    NOT_STARTED has no calls. IN_PROGRESS is unresolved, including an
    interruption between validation and publication. None is solver UNKNOWN.
    """
    case: Case
    arm: str
    binding: str
    status: str = "NOT_STARTED"
    calls: tuple[Call, ...] = ()


@dataclass(frozen=True)
class Trial:
    """Trusted parent plan, generated before any arm runs; one token per batch.

    paid_abstention selects a nonfinite table, not an observed abstention.
    Both tables request checked cuts at quiescence. A positive score charge
    can precede callback entry; use the guided call's score_calls and stop.
    The profile pins the configured dev policy, not the executing code bytes.
    Parent planning, routing, input comparison and certificate rechecking are
    outside the research arms' logical meter. Captured calls are kept in this
    parent process only, not durable or authenticated external receipts.
    Byte-identical valid results from different attempts cannot be traced
    to the original producer after copying.
    Per-adapter phase costs are logical ticks; zero means no ticks reported,
    not a claim that the phase was never entered. After an exception, a
    missing return does not imply that the failed call incurred no work.
    """
    cases: tuple[Case, ...]
    cap: int
    paid_abstention: bool = False

    def __post_init__(self):
        if (type(self.cases) is not tuple
                or any(type(c) is not Case or type(c.snapshot) is not Snapshot
                       or not valid(c.goal) for c in self.cases)
                or tuple(c.layer for c in self.cases) != LAYERS):
            raise ValueError("one predeclared case per layer, in canonical layer order")
        if type(self.cap) is not int or self.cap < 0 or type(self.paid_abstention) is not bool:
            raise ValueError("invalid cap or profile")

    @classmethod
    def from_stage_tasks(cls, tasks, cap, *, paid_abstention=False):
        """Use raw Stage A/B Tasks, before batch features, in the existing dev policy.

        No feature/model call or row filtering. Preserve input order, its
        original snapshot, and its query; generator metadata is not scored.
        """
        if type(tasks) is not tuple or any(type(t) is not Task for t in tasks):
            raise ValueError("a tuple of raw Stage A/B tasks is required")
        cases = tuple(Case(t.snapshot, t.query) for t in tasks)
        return cls(cases, cap, paid_abstention)

    def start(self):
        return _Attempt(self, token_hex(32))


@dataclass(frozen=True)
class _Attempt:
    plan: Trial
    token: str
    _ran: bool = field(default=False, init=False, repr=False, compare=False)
    _observed: tuple[Row, ...] = field(default=(), init=False, repr=False, compare=False)
    slots: tuple[Slot, ...] = field(init=False, repr=False, compare=False)

    def __post_init__(self):
        object.__setattr__(self, "slots", tuple(
            Slot(c, arm, self._binding(c, arm, self.plan.cap))
            for c in self.plan.cases for arm in ARMS
        ))

    def _binding(self, c, route, cap):
        table = "nonfinite" if self.plan.paid_abstention else "zero"
        digest = sha256(f"linked-dev-v3:checked-cut:{table}".encode("ascii")).hexdigest()
        return attempt_binding(c.snapshot, c.goal, route=route, logical_cap=cap,
                               profile_sha256=digest, attempt_token=self.token)

    def _call(self, c, route, cap):
        binding = self._binding(c, route, cap)
        if route == GUIDED:
            original = c
            nonfinite = self.plan.paid_abstention
            result = run_fixed_guidance_original(
                c.snapshot, c.goal, cap,
                fixed_scores=(float("nan") if nonfinite else 0,) * len(c.snapshot.rules),
                verify_negative=True,
            )
        else:
            mode = "whole" if route in (PRE_SCORE, FALLBACK) else route
            expected = _parent_query(c)
            original = adapt(SimpleNamespace(snapshot=c.snapshot, query=c.goal))
            if not _same_query(original, expected):
                raise ValueError("launch conversion changed original ordered input")
            result = run_horn_original_arm(original, cap, mode=mode)
        return Call(binding, route, cap, original, result)

    def _fallback(self, call):
        if call.route != GUIDED or call.result.stop != "nonfinite scores":
            return False
        if (not self.plan.paid_abstention or call.result.status != "UNKNOWN"
                or call.result.score_calls != 1):
            raise ValueError("inconsistent fixed-table abstention")
        return True

    @staticmethod
    def _route(c, arm):
        if arm != "guided_policy":
            return arm
        return GUIDED if c.layer == (True, False) else PRE_SCORE

    def run(self):
        if self._ran:
            raise ValueError("attempt already launched")
        object.__setattr__(self, "_ran", True)
        rows = []
        cap = self.plan.cap
        def publish(i, slot):
            slots = self.slots
            object.__setattr__(self, "slots", slots[:i] + (slot,) + slots[i + 1:])

        for i, slot in enumerate(self.slots):
            publish(i, replace(slot, status="IN_PROGRESS"))
            calls = ()
            try:
                c = slot.case
                call = self._call(c, self._route(c, slot.arm), cap)
                calls = (call,)
                if self._fallback(call):
                    calls += (self._call(c, FALLBACK, cap - call.result.used),)
                row = Row(slot.binding, calls)
                self._check_rows((slot,), (row,))
            except BaseException:
                publish(i, replace(slot, status="EXCEPTION", calls=calls))
                raise
            publish(i, replace(slot, status=row.result.status, calls=calls))
            rows.append(row)
        object.__setattr__(self, "_observed", tuple(rows))
        return self._observed

    def verify(self, rows):
        """Recheck evidence and compare to calls captured by this cooperative parent."""
        if not self._observed:
            raise ValueError("attempt has no captured launch results")
        self._check_rows(self.slots, rows)
        if rows != self._observed:
            raise ValueError("result differs from the captured local call")

    def _check_rows(self, slots, rows):
        if type(rows) is not tuple or len(rows) != len(slots):
            raise ValueError("missing, duplicate or extra trial rows")
        for slot, row in zip(slots, rows):
            c, arm = slot.case, slot.arm
            cap = self.plan.cap
            if (type(row) is not Row or type(row.binding) is not str
                    or row.binding != slot.binding or row.binding != self._binding(c, arm, cap)
                    or type(row.calls) is not tuple or not row.calls):
                raise ValueError("unbound trial row")
            route = self._route(c, arm)
            for i, call in enumerate(row.calls):
                kind = GuidedOriginalResult if route == GUIDED else IndexedResult
                if (type(call) is not Call or type(call.cap) is not int or call.cap != cap
                        or type(call.route) is not str or call.route != route
                        or type(call.binding) is not str or call.binding != self._binding(c, route, cap)
                        or type(call.result) is not kind or type(call.result.status) is not str
                        or type(call.result.stop) is not str
                        or any(type(getattr(call.result, f.name)) is not int
                               or getattr(call.result, f.name) < 0 for f in fields(kind)
                               if f.name not in ("status", "stop", "certificate"))
                        or not 0 <= call.result.used <= cap
                        or call.result.status not in ("VERIFIED", "NONDERIVED", "UNKNOWN")
                        or (call.result.certificate is None) != (call.result.status == "UNKNOWN")):
                    raise ValueError("unbound or invalid adapter call")
                self._recheck(c, call)
                fallback = self._fallback(call)
                if fallback == (i == len(row.calls) - 1):
                    raise ValueError("incorrect fallback continuation")
                cap -= call.result.used
                route = FALLBACK

    @staticmethod
    def _recheck(c, call):
        result = call.result
        if call.route == GUIDED:
            if (type(call.original) is not Case or call.original.snapshot is not c.snapshot
                    or not valid(call.original.goal) or call.original.goal != c.goal):
                raise ValueError("unbound guided input")
            if (result.score_type_ticks != min(call.cap, len(c.snapshot.rules))
                    or result.score_type_ticks > result.score
                    or (result.score_calls and result.score_type_ticks == result.score)):
                raise ValueError("inconsistent fixed-table accounting")
            original = SimpleNamespace(facts=c.snapshot.facts, rules=c.snapshot.rules, goal=c.goal)
        else:
            original = _parent_query(c)
            if not _same_query(call.original, original):
                raise ValueError("unbound ordered integer input")
        if result.status == "UNKNOWN":
            return
        positive = result.status == "VERIFIED"
        cert = result.certificate
        if type(cert) is not (tuple if positive else frozenset):
            raise ValueError("invalid immutable evidence type")
        # Replay from the parent's original rules, not the adapter's search
        # state. These replay ticks are verification overhead, never added
        # to the score/search/fallback costs or used to refill residual cap.
        if call.route == GUIDED and not positive:
            checked = check_original_symbolic_cut(original, cert, result.check)
        else:
            checked = check_original(original, positive, cert, result.check)
        if checked != (result.status, result.check):
            raise ValueError("evidence or checker cost does not replay")


@dataclass(frozen=True)
class GeneratedAttempt:
    """Local synthetic receipt. An undecided route stays NOT_STARTED.

    Selecting an adapter and calling it at cap zero can give UNKNOWN with no
    charged adapter work. Generation alone is not a routing decision.
    """

    case: Case
    cap: int
    profile: str
    generation: str
    table_opened: bool
    score_calls: int
    route: str
    adapter_status: str
    status: str
    stop: str
    costs: tuple[tuple[str, int], ...]
    certificate: tuple[int, ...] | frozenset[int] | None

    @property
    def used(self):
        return sum(n for _, n in self.costs)


class _InjectedGenerationFailure(Exception):
    pass


@dataclass(frozen=True)
class _IssuedTable:
    binding: str
    scores: tuple[int, ...]


_WIDE_BOUNDARY = 10**640


def _table_binding(case, cap, profile, token):
    snap = case.snapshot
    config = f"generated-dev-v1:zero:checked-cut:{profile}"
    # CPython can limit decimal conversion to 640 digits. Above that fixed
    # boundary bind both integers as delimited hex in a separate profile.
    # Only this header uses placeholders; the actual input and meter do not.
    if max(snap.version, cap) >= _WIDE_BOUNDARY:
        config = f"generated-dev-wide-v1:{snap.version:x}:{cap:x}:{config}"
        snap, cap = replace(snap, version=0), 0
    return attempt_binding(snap, case.goal, route="generate", logical_cap=cap,
                           profile_sha256=sha256(config.encode("ascii")).hexdigest(),
                           attempt_token=token)


def _generate_table(case, cap, profile, token, pay):
    """Issue the whole table under the producer's actual ordered input."""
    binding = _table_binding(case, cap, profile, token)
    if profile == "fail":
        raise _InjectedGenerationFailure
    scores = []
    for _ in case.snapshot.rules:
        pay("generation")
        scores.append(0)
    return _IssuedTable(binding, tuple(scores))


def run_generated_attempt(case, cap, *, profile):
    """Opt-in public synthetic boundary, separate from the existing fixed-table trial.

    Compare the same idle test before/after creating a zero table, or inject a
    failure immediately after the producer reserves its entry tick. Only the
    original-rule parent check may release evidence. Units are cooperative
    logical ticks, not wall time, memory, or complete execution accounting.
    The binding detects mixed-up whole replies from a trusted local producer,
    not retagging or tampering. Header bookkeeping is outside the logical meter.
    """
    if (type(case) is not Case or type(case.snapshot) is not Snapshot or not valid(case.goal)
            or type(cap) is not int or cap < 0
            or type(profile) is not str or profile not in ("before", "after", "fail")):
        raise ValueError("invalid generated development attempt")
    snap, goal = case.snapshot, case.goal
    m = Meter(cap)
    m.costs = dict.fromkeys(("eligibility", "prepare", "generation", "adapter",
                            "materialize", "parent_check"), 0)
    generation, route, adapter_status = "NOT_STARTED", "NOT_STARTED", "NOT_STARTED"
    opened, lookups = False, 0

    def pay(phase, n=1):
        m.phase = phase
        for _ in range(n):
            m.tick()

    def receipt(status="UNKNOWN", stop="", certificate=None):
        return GeneratedAttempt(case, cap, profile, generation, opened, lookups, route,
                                adapter_status, status, stop, tuple(m.costs.items()), certificate)

    def idle():
        for head, body in snap.rules:
            pay("eligibility")
            if head in snap.facts:
                continue
            for premise in body:
                pay("eligibility")
                if premise not in snap.facts:
                    break
            else:
                return False
        return True

    try:
        pay("eligibility", 2)
        bypass = case.layer != (True, False) or (profile == "before" and idle())
        # One logical preparation step for fixing the complete original input.
        # Not a claim that collecting/sorting the atoms is constant work.
        pay("prepare")
        ids = _parent_ids(case)
        original = _parent_query(case, ids)
        if bypass:
            route = PRE_SCORE
        else:
            try:
                pay("generation")
                generation = "STARTED"
                token = token_hex(32)
                expected = _table_binding(case, cap, profile, token)
                table = _generate_table(case, cap, profile, token, pay)
            except _InjectedGenerationFailure:
                generation, route = "STARTED_FAILED", FALLBACK
            else:
                generation = "PRODUCED"
                if (type(table) is not _IssuedTable or type(table.binding) is not str
                        or table.binding != expected):
                    return receipt(stop="generation:unbound table")
                route = "direct_after_generation" if profile == "after" and idle() else GUIDED
        if route == GUIDED:
            opened = True
            answer = run_fixed_guidance_original(snap, goal, cap - m.used,
                                                 fixed_scores=table.scores, verify_negative=True)
            lookups = answer.score_calls
        else:
            answer = run_horn_original_arm(original, cap - m.used, mode="whole")
        pay("adapter", answer.used)
        adapter_status = answer.status
        if adapter_status not in ("VERIFIED", "NONDERIVED"):
            return receipt(stop="adapter:" + answer.stop)

        positive, candidate = adapter_status == "VERIFIED", answer.certificate
        if route == GUIDED and not positive:
            mapped = []
            for atom in candidate:
                pay("materialize")
                mapped.append(ids[atom])
            candidate = frozenset(mapped)
        status, checked = check_original(original, positive, candidate, cap - m.used)
        pay("parent_check", checked)
        if status != adapter_status:
            return receipt(stop="parent_check:" + status)
        return receipt(status, certificate=candidate)
    except Stop:
        if generation == "STARTED":
            generation = "STARTED_STOPPED"
        return receipt(stop=m.phase)
