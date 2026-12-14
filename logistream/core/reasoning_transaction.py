"""Transactional reasoning workspace for the ledger profile (issue #56, second half).

Design: docs/phase6-recurrent-research.md section 4 ("Transaction contract");
report: docs/phase6-transaction.md. No performance claim.

* ``begin`` captures an immutable snapshot, the trusted tip, the coordinator
  epoch, the parsed query and a request ID. Speculative state (scores, the
  candidate answer, caches) lives in a private workspace that is never
  returned by reference.
* A logical ``Budget`` (loop_steps, rule_visits, proof_checks, depth,
  workspace_bytes) is enforced across the whole transaction; every retry and
  fallback is charged to the same meter.
* ``publish`` re-reads the caller's CURRENT trusted ledger state, requires the
  same tip AND the same coordinator epoch (an epoch catches ABA: a restored
  ledger whose tip equals an old pin), and re-checks the proof with the
  independent checker against the current snapshot and the original request.
  A checked answer for an older version is never reported as current.
* Publishing a derived answer writes nothing. Facts change only through the
  explicit ``Coordinator.admit`` control path (``ledger.append``), which also
  advances the epoch. There is no automatic pin update.
* Serialized use only: the coordinator refuses overlapping publish/admit calls
  (non-blocking lock). Atomicity holds inside one SQLite store only; nothing is
  claimed about an external pin store and the database together.
"""
from dataclasses import dataclass
import re
import threading

from logistream.core.ledger import Answer, DOMAIN, Ledger, RULES, parse, solve

COUNTERS = ('loop_steps', 'rule_visits', 'proof_checks', 'depth', 'workspace_bytes')
POLICIES = ('discard', 'restart')
_REQUEST = re.compile(r'[A-Za-z0-9._:-]{1,64}')
_TIP = re.compile(r'[0-9a-f]{64}')


class BudgetExhausted(Exception):
    pass


class ConcurrentUse(RuntimeError):
    pass


class _NegativeCheckerUnavailable(RuntimeError):
    pass


@dataclass(frozen=True)
class Budget:
    loop_steps: int = 0
    rule_visits: int = 5000
    proof_checks: int = 72
    depth: int = 8
    workspace_bytes: int = 1 << 16

    def __post_init__(self):
        for k in COUNTERS:
            v = getattr(self, k)
            if type(v) is not int or v < 0:
                raise ValueError(f'{k} must be a nonnegative int')


class Meter:
    """Cumulative charges against one Budget; depth is a maximum, not a sum."""

    def __init__(self, budget):
        if type(budget) is not Budget:
            raise ValueError('budget')
        self.budget = budget
        self.used = dict.fromkeys(COUNTERS, 0)

    def remaining(self, k):
        return getattr(self.budget, k) - self.used[k]

    def charge(self, k, n):
        if k not in COUNTERS or type(n) is not int or n < 0:
            raise ValueError('charge')
        new = max(self.used[k], n) if k == 'depth' else self.used[k] + n
        if new > getattr(self.budget, k):
            self.used[k] = getattr(self.budget, k)
            raise BudgetExhausted(k)
        self.used[k] = new


def _recheck_nonderived(snap, goal, meter, validate_nonderivation):
    """Internal finite-profile audit, called after binding under the coordinator lock."""
    if snap.rules is not RULES:
        return False
    if not meter.remaining('proof_checks'):
        raise BudgetExhausted('proof_checks')

    # Prepay a conservative logical preparation bound: entry and goal, domain
    # tables, reverse edges and at most two queue visits per fact, converted
    # facts, bounded-arity original rules, and every exclusion-set probe.
    # Eight logical bytes per unit represents transient slots, not Python RSS.
    n, f, r = len(DOMAIN), len(snap.facts), len(snap.rules)
    prep = 2 + 4 * n + 4 * f + 4 * r + n * n
    meter.charge('rule_visits', prep)
    meter.charge('workspace_bytes', 8 * prep)

    # A finite-graph proposal only; the independent checker below reads every
    # original rule, not an index or just the support used by this producer.
    _, source, target = goal
    incoming = {name: [] for name in DOMAIN}
    for _, a, b in snap.facts:
        incoming[b].append(a)
    todo = list(incoming[target])
    ancestors = set()
    while todo:
        a = todo.pop()
        if a not in ancestors:
            ancestors.add(a)
            todo.extend(incoming[a])
    if source in ancestors:
        return False

    ids = {name: i for i, name in enumerate(DOMAIN)}
    offsets = {'parent': 0, 'ancestor': n * n}

    def encode(atom):
        pred, a, b = atom
        return offsets[pred] + n * ids[a] + ids[b]

    cut = {encode(('parent', a, b)) for a in DOMAIN for b in DOMAIN
           if ('parent', a, b) not in snap.facts}
    cut.update(encode(('ancestor', a, target)) for a in DOMAIN if a not in ancestors)
    facts = frozenset(map(encode, snap.facts))
    rules = tuple((encode(h), tuple(map(encode, b))) for h, b in snap.rules)
    meter.charge('proof_checks', 1)

    def tick():
        meter.charge('rule_visits', 1)

    return validate_nonderivation(facts, rules, encode(goal), cut, tick)


@dataclass(frozen=True)
class Published:
    """A derived answer valid for exactly (tip, epoch). Not an admission."""
    request_id: str
    tip: str
    epoch: int
    answer: Answer


@dataclass(frozen=True)
class Outcome:
    status: str            # PUBLISHED, NONDERIVED, STALE, UNKNOWN, CANCELLED
    request_id: str
    published: Published = None
    reason: str = ''
    used: tuple = ()       # ((counter, amount), ...)
    tip: str = ''          # the version the status refers to ('' when none was checked)
    epoch: int = -1


class Coordinator:
    """Owns the trusted ledger, its pin and an epoch. Caller-serialized."""

    def __init__(self, ledger, tip):
        if type(ledger) is not Ledger or type(tip) is not str or not _TIP.fullmatch(tip):
            raise ValueError('ledger or tip')
        ledger.read(tip)           # the pin must match the stored history
        self._ledger, self._tip, self._epoch = ledger, tip, 0
        self._lock = threading.Lock()

    @property
    def tip(self):
        return self._tip

    @property
    def epoch(self):
        return self._epoch

    def _enter(self):
        if not self._lock.acquire(blocking=False):
            raise ConcurrentUse('overlapping publish/admit; serialize callers')

    def admit(self, records):
        """The only path that changes facts: one SQLite transaction, then the pin and epoch."""
        self._enter()
        try:
            tip = self._ledger.append(self._tip, list(records))
            self._tip, self._epoch = tip, self._epoch + 1
            return tip
        finally:
            self._lock.release()

    def restored(self, tip):
        """Record an external restore: the pin may equal an old one, the epoch never does."""
        self._enter()
        try:
            self._ledger.read(tip)
            self._tip, self._epoch = tip, self._epoch + 1
        finally:
            self._lock.release()

    def current(self):
        snap, _, digest = self._ledger.read(self._tip)
        return snap, digest, self._epoch

    def begin(self, text, request_id, budget=Budget()):
        return Transaction(self, text, request_id, budget)

    def _begin_checked_nonderived(self, text, request_id, budget=Budget()):
        """Development-only: NONDERIVED additionally requires an independent check."""
        return _CheckedNonderivedTransaction(self, text, request_id, budget)


@dataclass(frozen=True)
class _Request:
    text: str
    query: tuple
    request_id: str
    initial_tip: str
    initial_epoch: int


class Transaction:
    """One request. States: OPEN -> DONE | CANCELLED. Never writes the ledger."""

    _require_negative_recheck = False

    def __init__(self, coordinator, text, request_id, budget):
        if type(request_id) is not str or not _REQUEST.fullmatch(request_id):
            raise ValueError('request id')
        query = parse(text, 'ancestor')       # raises before any state is captured
        self._co = coordinator
        self.meter = Meter(budget)
        self._state = 'OPEN'
        self._capture()
        self._request = _Request(text, query, request_id, self.tip, self.epoch)

    # A restart changes only the active snapshot/version, never the request.
    text = property(lambda self: self._request.text)
    query = property(lambda self: self._request.query)
    request_id = property(lambda self: self._request.request_id)
    snapshot = property(lambda self: self._capture_data[0])
    tip = property(lambda self: self._capture_data[1])
    epoch = property(lambda self: self._capture_data[2])
    state = property(lambda self: self._state)

    def _capture(self):
        self._capture_data = self._co.current()   # (frozen Snapshot, tip, epoch)
        self._workspace = {}

    def _check_open(self):
        if self.state != 'OPEN':
            raise RuntimeError(f'transaction {self.state}')

    def workspace(self):
        """A detached copy for inspection; mutating it cannot change the transaction."""
        return {k: (list(v) if type(v) is list else v) for k, v in self._workspace.items()}

    def run(self, rank=None, loops=0):
        """Speculative derivation on the captured snapshot within the remaining budget.

        ``rank`` orders rule attempts (untrusted; it cannot accept anything);
        ``loops`` is the number of neural loop steps spent producing it.
        """
        self._check_open()
        self._workspace = {}          # a failed run never leaves an older answer behind
        try:
            self.meter.charge('loop_steps', loops)
            fuel = self.meter.remaining('rule_visits')
            checks = self.meter.remaining('proof_checks')
            ans = solve(self.snapshot, self.tip, self.text, rank=rank, fuel=fuel,
                        max_depth=self.meter.budget.depth, max_checks=checks)
            self.meter.charge('rule_visits', ans.attempts)
            self.meter.charge('proof_checks', ans.checks)
            self.meter.charge('depth', ans.depth)
            self.meter.charge('workspace_bytes', len(repr(ans.proof).encode()))
            if self.state == 'CANCELLED':
                return 'CANCELLED'
            self._check_open()
            if ans.status == 'UNKNOWN':
                # solve stopped at a limit. Its result does not say which one, so name
                # every counter that may have bound (depth truncation is always possible).
                names = (['rule_visits'] if ans.attempts >= fuel else []) + (
                    ['proof_checks'] if ans.checks >= checks else []) + ['depth']
                raise BudgetExhausted('|'.join(names))
        except BudgetExhausted:
            if self.state == 'CANCELLED':
                return 'CANCELLED'
            self._state = 'EXHAUSTED'
            raise
        self._workspace = {'answer': ans, 'scores': [] if rank is None else ['ranked'], 'loops': loops}
        return ans.status

    def cancel(self):
        if self.state == 'OPEN':
            self._state = 'CANCELLED'
            self._workspace = {}

    def _used(self):
        return tuple(sorted(self.meter.used.items()))

    def _cancelled(self, **version):
        return Outcome('CANCELLED', self.request_id, used=self._used(), **version)

    def publish(self, policy='discard', rank=None, loops=0, _hook=None):
        """Version check + independent recheck against the coordinator's current state."""
        if policy not in POLICIES:
            raise ValueError('policy')
        if self.state == 'CANCELLED':
            return self._cancelled()
        if self.state == 'EXHAUSTED':
            self._state = 'DONE'
            return Outcome('UNKNOWN', self.request_id, reason='budget exhausted', used=self._used())
        self._check_open()
        co = self._co
        co._enter()
        ver = {}
        try:
            while True:
                # Also checked after each restart: cancellation is terminal.
                if self.state == 'CANCELLED':
                    return self._cancelled(**ver)
                self._check_open()
                ans = self._workspace.get('answer')
                if ans is None:
                    raise RuntimeError('run before publish')
                snap, tip, epoch = co.current()
                ver = dict(tip=tip, epoch=epoch)
                if _hook:
                    _hook('checked-version')
                if self.state == 'CANCELLED':
                    return self._cancelled(**ver)
                self._check_open()
                fresh = tip == self.tip and epoch == self.epoch and snap.identity == self.snapshot.identity
                if fresh:
                    break
                if policy == 'discard':
                    self._state, self._workspace = 'DONE', {}
                    return Outcome('STALE', self.request_id, reason='version changed', used=self._used(),
                                   tip=tip, epoch=epoch)
                self._capture()                       # restart under the remaining budget
                self.run(rank=rank, loops=loops)      # BudgetExhausted -> UNKNOWN below
            # Bind both outcomes to the original syntax and the current version.
            bound = (ans.query == self.query == parse(self.text, 'ancestor')
                     and ans.tip == tip and ans.identity == snap.identity)
            if bound and ans.status == 'VERIFIED':
                self.meter.charge('proof_checks', 1)
                bound = ans.recheck(snap, tip, self.text)
                if bound and _hook:
                    _hook('rechecked')
            elif bound and ans.status == 'NONDERIVED' and self._require_negative_recheck:
                bound = _recheck_nonderived(snap, self.query, self.meter, self._negative_validator)
            if self.state == 'CANCELLED':
                return self._cancelled(**ver)
            self._check_open()
            self._state = 'DONE'
            if not bound:
                return Outcome('UNKNOWN', self.request_id, reason='recheck failed', used=self._used(), **ver)
            if ans.status == 'VERIFIED':
                return Outcome('PUBLISHED', self.request_id, Published(self.request_id, tip, epoch, ans),
                               used=self._used(), **ver)
            if ans.status == 'NONDERIVED':
                reason = 'checked negative cut' if self._require_negative_recheck else 'saturated'
                return Outcome('NONDERIVED', self.request_id, reason=reason, used=self._used(), **ver)
            return Outcome('UNKNOWN', self.request_id, reason='no proof', used=self._used(), **ver)
        except BudgetExhausted as e:
            if self.state == 'CANCELLED':
                return self._cancelled(**ver)
            self._state, self._workspace = 'DONE', {}
            return Outcome('UNKNOWN', self.request_id, reason=f'budget {e}', used=self._used(), **ver)
        finally:
            co._lock.release()


class _CheckedNonderivedTransaction(Transaction):
    _require_negative_recheck = True

    def __init__(self, coordinator, text, request_id, budget):
        # Resolve the fixed package dependency before capturing a snapshot or
        # constructing a meter. Publication takes no import or caller callback.
        try:
            from logistream.core._horn_original_evidence import _validate_nonderivation
        except ImportError as exc:
            raise _NegativeCheckerUnavailable('package negative checker unavailable') from exc
        if not callable(_validate_nonderivation):
            raise _NegativeCheckerUnavailable('package negative checker unavailable')
        self._negative_validator = _validate_nonderivation
        super().__init__(coordinator, text, request_id, budget)
