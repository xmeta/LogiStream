"""In-process, synthetic-only #69 preflight. Never a performance or worker receipt."""
from dataclasses import dataclass, field, fields
from hashlib import sha256
from secrets import token_hex
from types import SimpleNamespace

from logistream.core.semantic_core import Snapshot, valid
from reproduction.horn_attempt_binding_dev import attempt_binding
from reproduction.horn_budget_followup import adapt
from reproduction.horn_guided_original_dev import GuidedOriginalResult, run_fixed_guidance_original
from reproduction.horn_indexed_original_dev import IndexedResult, run_horn_original_arm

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


@dataclass(frozen=True)
class Call:
    binding: str
    route: str
    cap: int
    result: IndexedResult | GuidedOriginalResult


@dataclass(frozen=True)
class Row:
    binding: str
    calls: tuple[Call, ...]

    @property
    def result(self):
        return self.calls[-1].result


@dataclass(frozen=True)
class Trial:
    """Trusted parent plan, generated before any arm runs; one token per batch.

    The profile pins the configured dev policy, not the executing code bytes.
    Parent planning, routing and ordered integer adaptation are unmetered.
    Per-adapter phase costs are logical ticks; zero means no ticks reported,
    not a claim that the phase was never entered. Missing calls did not run.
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

    def start(self):
        return _Attempt(self, token_hex(32))


@dataclass(frozen=True)
class _Attempt:
    plan: Trial
    token: str
    _ran: bool = field(default=False, init=False, repr=False, compare=False)

    def _binding(self, c, route, cap):
        policy = "nonfinite-table" if self.plan.paid_abstention else "zero-table-with-checked-cut"
        digest = sha256(("linked-dev-v1:" + policy).encode("ascii")).hexdigest()
        return attempt_binding(c.snapshot, c.goal, route=route, logical_cap=cap,
                               profile_sha256=digest, attempt_token=self.token)

    def _call(self, c, route, cap):
        binding = self._binding(c, route, cap)
        if route == GUIDED:
            abstain = self.plan.paid_abstention
            result = run_fixed_guidance_original(
                c.snapshot, c.goal, cap,
                fixed_scores=(float("nan") if abstain else 0,) * len(c.snapshot.rules),
                verify_negative=not abstain,
            )
        else:
            mode = "whole" if route in (PRE_SCORE, FALLBACK) else route
            result = run_horn_original_arm(adapt(SimpleNamespace(snapshot=c.snapshot, query=c.goal)),
                                           cap, mode=mode)
        return Call(binding, route, cap, result)

    def _fallback(self, call):
        return (self.plan.paid_abstention and call.route == GUIDED
                and call.result.status == "UNKNOWN" and call.result.stop == "nonfinite scores")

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
        for c in self.plan.cases:
            for arm in ARMS:
                outer = self._binding(c, arm, cap)
                route = self._route(c, arm)
                call = self._call(c, route, cap)
                calls = (call,)
                if self._fallback(call):
                    calls += (self._call(c, FALLBACK, cap - call.result.used),)
                rows.append(Row(outer, calls))
        rows = tuple(rows)
        self.verify(rows)
        return rows

    def verify(self, rows):
        """Reject accidental swaps, omissions and cap resets, not forged code/results."""
        expected = tuple((c, arm) for c in self.plan.cases for arm in ARMS)
        if type(rows) is not tuple or len(rows) != len(expected):
            raise ValueError("missing, duplicate or extra trial rows")
        for (c, arm), row in zip(expected, rows):
            cap = self.plan.cap
            if (type(row) is not Row or row.binding != self._binding(c, arm, cap)
                    or type(row.calls) is not tuple or not row.calls):
                raise ValueError("unbound trial row")
            route = self._route(c, arm)
            for i, call in enumerate(row.calls):
                kind = GuidedOriginalResult if route == GUIDED else IndexedResult
                if (type(call) is not Call or type(call.cap) is not int or call.cap != cap
                        or call.route != route or call.binding != self._binding(c, route, cap)
                        or type(call.result) is not kind
                        or any(type(getattr(call.result, f.name)) is not int
                               or getattr(call.result, f.name) < 0 for f in fields(kind)
                               if f.name not in ("status", "stop", "certificate"))
                        or not 0 <= call.result.used <= cap
                        or call.result.status not in ("VERIFIED", "NONDERIVED", "UNKNOWN")
                        or (call.result.certificate is None) != (call.result.status == "UNKNOWN")):
                    raise ValueError("unbound or invalid adapter call")
                fallback = self._fallback(call)
                if fallback == (i == len(row.calls) - 1):
                    raise ValueError("incorrect fallback continuation")
                cap -= call.result.used
                route = FALLBACK
