"""Transactional reasoning with an explicit logical budget (issue #56, non-learned part).

A ``Transaction`` is one reasoning request against one trusted state. At begin
it captures a private, immutable copy of the snapshot together with the
trusted tip, a request ID and the query. All speculative state (recurrent
hidden states, candidate scores, temporary caches, copies of trusted memory
arrays, the search's own tables and the candidate proof) lives in a private
workspace that never aliases a caller array and is never persisted.

Every reasoning operation is charged to the five-counter ``Budget`` from
docs/phase6-recurrent-research.md section 4:

* ``loop_steps``: recurrent passes reported through ``step``, cumulative.
* ``rule_visits``: one unit per rule indexed, per agenda candidate fired,
  per dependent rule notified and per same-head rule retired, cumulative.
* ``proof_checks``: one unit per call of the independent checker, cumulative.
* ``depth``: a limit on derivation depth (facts are depth 0).
* ``workspace_bytes``: a limit on logical bytes held at any one time
  (8 bytes per scalar; see ``_value_bytes``). Not RSS.

Restarts and fallbacks draw on the same counters. Capturing and validating
inputs (copying a snapshot, recomputing its identity) is fixed overhead and is
not charged; wall time and RSS are not enforced.

``publish`` compares the caller's current snapshot and tip with the captured
pair as one key (version, recomputed identity, tip) plus exact fact and rule
equality, then re-validates any proof with ``semantic_core.verify`` against
the caller's current snapshot. A stale transaction is discarded (UNKNOWN,
reason ``stale``) or, on request, restarted on the current pair with the
remaining budget. Outcomes keep the existing semantics: VERIFIED needs a proof
that passes the checker; NONDERIVED needs complete saturation with no
depth-truncated rule whose head stayed underived; anything else is UNKNOWN.
Publishing an answer is not admission: this module has no path that writes
facts, ledger records or pins. Authoritative state is never written here, so
exceptions, cancellation, invalid input, stale versions and exhausted budgets
leave it unchanged.

Serialized use only. A transaction is not thread-safe and uses no lock or
compare-and-swap; reentrant calls (for example from a ``poll`` callback) raise
RuntimeError and abort the transaction, except ``cancel``, which only requests
cancellation while a search runs. Callers that publish concurrently need a
lock over the whole version+snapshot+tip publication boundary, which this
module does not provide.

The stopping-signal helpers (``delta``, ``change``, ``margin``,
``converged``) only choose between another loop step and switching to the
budgeted search. They never accept a result.
"""
from contextlib import contextmanager
from dataclasses import dataclass, fields
import math
import numbers
import re

import numpy as np

from logistream.core.semantic_core import Snapshot, atom, valid, verify

VERIFIED, NONDERIVED, UNKNOWN = 'VERIFIED', 'NONDERIVED', 'UNKNOWN'
CANDIDATE = 'CANDIDATE'          # unchecked speculative proof in the workspace
LOOP, SEARCH = 'loop', 'search'  # the only decisions a stopping signal makes
COUNTERS = ('loop_steps', 'rule_visits', 'proof_checks', 'depth', 'workspace_bytes')
MAX_COUNTER = 2**63 - 1
TIP = re.compile('[0-9a-f]{64}')


def _count(x, name):
    if type(x) is not int or not 0 <= x <= MAX_COUNTER:
        raise ValueError(f'{name} must be a nonnegative integer')
    return x


@dataclass(frozen=True)
class Budget:
    """Explicit logical budget. Exact ints only (no bool, float or NumPy int)."""
    loop_steps: int
    rule_visits: int
    proof_checks: int
    depth: int
    workspace_bytes: int

    def __post_init__(self):
        for f in fields(self):
            _count(getattr(self, f.name), f.name)


@dataclass(frozen=True)
class Usage:
    """Counters spent so far; ``depth`` is the deepest derivation reached and
    ``workspace_bytes`` the peak held."""
    loop_steps: int
    rule_visits: int
    proof_checks: int
    depth: int
    workspace_bytes: int


class _Exhausted(Exception):
    def __init__(self, counter):
        super().__init__(counter)
        self.counter = counter


class _Meter:
    def __init__(self, budget):
        self.budget = budget
        self.used = {'loop_steps': 0, 'rule_visits': 0, 'proof_checks': 0}
        self.depth = self.held = self.peak = 0

    def left(self, counter):
        return getattr(self.budget, counter) - self.used[counter]

    def charge(self, counter, n=1):
        if n > self.left(counter):
            raise _Exhausted(counter)
        self.used[counter] += n

    def hold(self, n):
        if n > self.budget.workspace_bytes - self.held:
            raise _Exhausted('workspace_bytes')
        self.held += n
        self.peak = max(self.peak, self.held)

    def release(self, n):
        self.held -= n

    def usage(self):
        return Usage(self.used['loop_steps'], self.used['rule_visits'],
                     self.used['proof_checks'], self.depth, self.peak)


# ---------------------------------------------------------------- signals

def _real_array(x, name):
    """Private float64 copy of a nonempty real array; finiteness not checked."""
    if isinstance(x, (str, bytes)) or x is None:
        raise ValueError(f'{name} must be a real array')
    try:
        a = np.array(x, copy=True)
    except Exception:
        raise ValueError(f'{name} must be a real array') from None
    if a.dtype.kind not in 'iuf' or a.ndim < 1 or a.size < 1:
        raise ValueError(f'{name} must be a nonempty real array')
    a = a.astype(np.float64, copy=False)
    a.setflags(write=False)
    return a


def _finite_array(x, name):
    a = _real_array(x, name)
    if not np.isfinite(a).all():
        raise ValueError(f'{name} is nonfinite')
    return a


def _real(x, name, finite=True):
    if isinstance(x, bool) or not isinstance(x, numbers.Real):
        raise ValueError(f'{name} must be a real number')
    try:
        f = float(x)
    except Exception:
        raise ValueError(f'{name} must be a real number') from None
    if finite and not math.isfinite(f):
        raise ValueError(f'{name} is nonfinite')
    return f


def _scores(logits, name='logits', finite=True):
    """Copy a {legal ID: real} mapping into a sorted tuple of (int, float)."""
    if not isinstance(logits, dict):
        raise ValueError(f'{name} must be a dict of legal ID to score')
    out = []
    for k, v in logits.items():
        if type(k) is not int or k < 0:
            raise ValueError(f'{name} keys must be nonnegative int IDs')
        out.append((k, _real(v, name, finite)))
    return tuple(sorted(out))


def delta(h, h_prev, epsilon=1e-12):
    """delta_r = ||h_r - h_(r-1)|| / (||h_r|| + epsilon), L2 over all entries.

    ``None`` when there is no previous state (the first step). Arrays must be
    finite, real and of equal shape; epsilon must be finite and positive.
    """
    eps = _real(epsilon, 'epsilon')
    if eps <= 0:
        raise ValueError('epsilon must be positive')
    h = _finite_array(h, 'h')
    if h_prev is None:
        return None
    p = _finite_array(h_prev, 'h_prev')
    if p.shape != h.shape:
        raise ValueError('shape mismatch')
    value = float(np.linalg.norm(h - p)) / (float(np.linalg.norm(h)) + eps)
    if not math.isfinite(value):
        raise ValueError('delta is nonfinite')
    return value


@dataclass(frozen=True)
class Change:
    value: float | None  # total variation on the common IDs; None if undefined
    common: int          # |C_r ∩ C_(r-1)|
    same_set: bool       # C_r == C_(r-1)


def _softmax(xs):
    top = max(xs)
    e = [math.exp(x - top) for x in xs]
    s = sum(e)
    return [v / s for v in e]


def change(logits, logits_prev):
    """change_r = TV(softmax(l_r|C), softmax(l_(r-1)|C)) with C the common IDs.

    Inputs map stable legal candidate IDs to finite scores. If C is empty the
    value is ``None`` (undefined). ``same_set`` is False when the candidate
    sets differ; such a step is never treated as converged (see ``converged``).
    """
    cur, prev = dict(_scores(logits)), dict(_scores(logits_prev, 'logits_prev'))
    common = sorted(cur.keys() & prev.keys())
    same = cur.keys() == prev.keys()
    if not common:
        return Change(None, 0, same)
    p = _softmax([cur[i] for i in common])
    q = _softmax([prev[i] for i in common])
    return Change(0.5 * sum(abs(a - b) for a, b in zip(p, q)), len(common), same)


def margin(logits):
    """top1 - top2 of the current scores; +inf for one candidate, None if empty."""
    xs = sorted((v for _, v in _scores(logits)), reverse=True)
    if not xs:
        return None
    return math.inf if len(xs) == 1 else xs[0] - xs[1]


@dataclass(frozen=True)
class StopRule:
    """Heuristic thresholds, to be fixed on development data (not here)."""
    delta_max: float
    change_max: float
    margin_min: float = 0.0

    def __post_init__(self):
        for f in fields(self):
            x = _real(getattr(self, f.name), f.name)
            if x < 0:
                raise ValueError(f'{f.name} must be nonnegative')
            object.__setattr__(self, f.name, x)


def converged(delta_r, change_r, margin_r, rule):
    """True only if every signal is defined, the candidate set is unchanged and
    each threshold holds. Convergence means "stop looping and search", never
    acceptance of an answer."""
    if type(rule) is not StopRule or (change_r is not None and type(change_r) is not Change):
        raise ValueError('rule or change')
    return (delta_r is not None and delta_r <= rule.delta_max
            and change_r is not None and change_r.value is not None and change_r.same_set
            and change_r.value <= rule.change_max
            and margin_r is not None and margin_r >= rule.margin_min)


@dataclass(frozen=True)
class Signal:
    decision: str          # LOOP or SEARCH; never an acceptance
    reason: str            # 'continue', 'converged', 'loop_steps', 'workspace_bytes', 'nonfinite'
    delta: float | None
    change: Change | None
    margin: float | None


# ---------------------------------------------------------------- results

@dataclass(frozen=True)
class SearchReport:
    """Speculative result held in the workspace; not an answer."""
    status: str      # CANDIDATE, NONDERIVED or UNKNOWN
    reason: str
    usage: Usage


@dataclass(frozen=True)
class Outcome:
    status: str      # VERIFIED, NONDERIVED or UNKNOWN
    reason: str
    request_id: str
    tip: str         # the pin the status is relative to
    identity: str
    version: int
    query: tuple
    proof: tuple
    usage: Usage
    restarts: int
    fallback: bool   # the search had no valid scores and used fair order only

    def recheck(self, snapshot, tip, query, request_id):
        """Caller supplies the trusted pair and the request it expects."""
        try:
            snap, key = _capture(snapshot, tip)
            q = _query(query)
        except ValueError:
            return False
        return (self.status == VERIFIED and request_id == self.request_id
                and key == (self.version, self.identity, self.tip) and q == self.query
                and verify(snap, snap.identity, q, self.proof, max(1, len(self.proof))))


def _capture(snapshot, tip):
    """Private fresh copy (revalidated, identity recomputed) and its key."""
    if type(snapshot) is not Snapshot:
        raise ValueError('snapshot must be a Snapshot')
    if type(tip) is not str or not TIP.fullmatch(tip):
        raise ValueError('missing or invalid tip')
    snap = Snapshot(snapshot.version, snapshot.facts, snapshot.rules)
    return snap, (snap.version, snap.identity, tip)


def _query(query):
    if type(query) is str:
        if len(query.encode()) > 256:
            raise ValueError('query too long')
        return atom(query)
    if not valid(query):
        raise ValueError('invalid query')
    return tuple(query)


def _value_bytes(v):
    if v is None:
        return 0
    if type(v) is bool:
        return 8
    if type(v) is int:
        return max(8, (v.bit_length() + 8) // 8)
    if type(v) is float:
        return 8
    if type(v) is str:
        return len(v.encode())
    if type(v) is bytes:
        return len(v)
    if type(v) is tuple:
        return 8 * len(v) + sum(_value_bytes(x) for x in v)
    if type(v) is np.ndarray:
        return int(v.nbytes)
    raise ValueError('cache values must be None, bool, int, float, str, bytes, tuple or ndarray')


def _freeze(v):
    """Immutable private copy of a cache value."""
    if type(v) is tuple:
        return tuple(_freeze(x) for x in v)
    if type(v) is np.ndarray:
        if v.dtype.kind not in 'biuf':
            raise ValueError('cache arrays must be numeric')
        a = np.array(v, copy=True)
        a.setflags(write=False)
        return a
    _value_bytes(v)
    return v


def _thaw(v):
    if type(v) is tuple:
        return tuple(_thaw(x) for x in v)
    return np.array(v, copy=True) if type(v) is np.ndarray else v


def _node_bytes(node):
    return 8 * (len(node[0]) + 2 + len(node[2]))


def _copy_proof(proof):
    """Rebuild a proof from exact tuples, ints and strs; reject anything else."""
    if type(proof) is not tuple:
        raise ValueError('proof must be a tuple')
    out = []
    for node in proof:
        if type(node) is not tuple or len(node) != 3:
            raise ValueError('proof node')
        a, r, refs = node
        if (type(a) is not tuple or not all(type(x) is str for x in a) or type(r) is not int
                or type(refs) is not tuple or not all(type(i) is int for i in refs)):
            raise ValueError('proof node')
        out.append((tuple(a), r, tuple(refs)))
    return tuple(out)


def _proof_depth(proof):
    depths = []
    for _, r, refs in proof:
        if r == -1 or not refs or not all(0 <= i < len(depths) for i in refs):
            depths.append(0)   # malformed nodes are left to the checker
        else:
            depths.append(1 + max(depths[i] for i in refs))
    return depths[-1] if depths else 0


# ---------------------------------------------------------------- transaction

class Transaction:
    """One serialized reasoning request. See the module docstring."""

    def __init__(self, snapshot, tip, request_id, query, budget, *, memory=None):
        if isinstance(budget, dict):
            if set(budget) != set(COUNTERS):
                raise ValueError('budget must name exactly the five counters')
            budget = Budget(**budget)
        if type(budget) is not Budget:
            raise ValueError('budget must be a Budget')
        if type(request_id) is not str or not 0 < len(request_id.encode()) <= 128:
            raise ValueError('request_id must be a nonempty str of at most 128 bytes')
        snap, key = _capture(snapshot, tip)
        q = _query(query)
        frozen = {}
        if memory is not None:
            if not isinstance(memory, dict) or not all(type(k) is str for k in memory):
                raise ValueError('memory must be a dict of str to array')
            frozen = {k: _finite_array(v, f'memory[{k!r}]') for k, v in memory.items()}
        meter = _Meter(budget)
        try:
            meter.hold(sum(a.nbytes for a in frozen.values()))
        except _Exhausted:
            raise ValueError('memory exceeds workspace_bytes') from None
        self._meter = meter
        self._request_id, self._query = request_id, q
        self._snap, self._key = snap, key
        self._memory = frozen
        self._hidden = self._prev_hidden = None
        self._logits = None          # tuple of (legal ID, score) from the last valid step
        self._cache = {}
        self._proof = ()
        self._report = None
        self._closed = None
        self._busy = self._cancel_requested = False
        self._restarts = 0
        self._fallback = False

    # ---- introspection (copies only)

    @property
    def request_id(self):
        return self._request_id

    @property
    def query(self):
        return self._query

    @property
    def closed(self):
        """None while open, else 'published', 'cancelled' or 'aborted'."""
        return self._closed

    @property
    def held_bytes(self):
        return self._meter.held

    def remaining(self):
        m = self._meter
        return Budget(m.left('loop_steps'), m.left('rule_visits'), m.left('proof_checks'),
                      m.budget.depth, m.budget.workspace_bytes - m.held)

    def usage(self):
        return self._meter.usage()

    def hidden(self):
        """A fresh writable copy of the latest hidden state, or None."""
        self._open()
        return None if self._hidden is None else np.array(self._hidden, copy=True)

    def scores(self):
        self._open()
        return None if self._logits is None else dict(self._logits)

    def read_memory(self, name):
        self._open()
        if name not in self._memory:
            raise ValueError('unknown memory array')
        return np.array(self._memory[name], copy=True)

    def report(self):
        return self._report

    # ---- guards

    def _open(self):
        if self._busy:
            raise RuntimeError('reentrant use: transactions require serialized use')
        if self._closed:
            raise ValueError(f'transaction {self._closed}')

    @contextmanager
    def _mutating(self):
        self._busy = True
        try:
            yield
        except BaseException:
            self._discard('aborted')
            raise
        finally:
            self._busy = False

    def _clear(self):
        self._memory, self._cache = {}, {}
        self._hidden = self._prev_hidden = self._logits = None
        self._proof = ()
        self._meter.release(self._meter.held)

    def _discard(self, why):
        self._clear()
        self._report = None
        self._closed = why

    def cancel(self):
        """Discard the workspace. During a running search this only requests
        cancellation; the search stops before its next firing."""
        if self._busy:
            self._cancel_requested = True
            return
        if not self._closed:
            self._discard('cancelled')

    # ---- speculative operations

    def step(self, hidden, logits, rule=None):
        """Report one recurrent pass: hidden state h_r and candidate scores l_r.

        Malformed input (types, shapes, IDs outside the rule table) raises
        ValueError and changes nothing. Otherwise one loop step is charged,
        because the pass has already run; nonfinite values or a workspace
        overflow then store nothing and return SEARCH. The workspace is
        replaced atomically or not at all. ``rule=None`` never converges
        (the fixed full-R control). With no loop step left, nothing is charged
        or stored and the decision is SEARCH.
        """
        self._open()
        if self._report is not None:
            raise ValueError('search already ran')
        if rule is not None and type(rule) is not StopRule:
            raise ValueError('rule must be a StopRule or None')
        h = _real_array(hidden, 'hidden')
        scores = _scores(logits, finite=False)
        if any(i >= len(self._snap.rules) for i, _ in scores):
            raise ValueError('logits key is not a legal rule ID')
        if self._hidden is not None and h.shape != self._hidden.shape:
            raise ValueError('hidden shape changed')
        m = self._meter
        if m.left('loop_steps') == 0:
            return Signal(SEARCH, 'loop_steps', None, None, None)
        with self._mutating():
            m.charge('loop_steps')
            if not (np.isfinite(h).all() and all(math.isfinite(v) for _, v in scores)):
                return Signal(SEARCH, 'nonfinite', None, None, None)
            d = delta(h, self._hidden)
            c = None if self._logits is None else change(dict(scores), dict(self._logits))
            g = margin(dict(scores))
            old = (0 if self._hidden is None else self._hidden.nbytes) + \
                  (0 if self._prev_hidden is None else self._prev_hidden.nbytes) + \
                  16 * len(self._logits or ())
            new = h.nbytes + (0 if self._hidden is None else self._hidden.nbytes) + 16 * len(scores)
            m.release(old)
            try:
                m.hold(new)
            except _Exhausted:
                m.hold(old)  # cannot fail: it was held a moment ago
                return Signal(SEARCH, 'workspace_bytes', d, c, g)
            self._prev_hidden, self._hidden, self._logits = self._hidden, h, scores
            if rule is not None and converged(d, c, g, rule):
                return Signal(SEARCH, 'converged', d, c, g)
            if m.left('loop_steps') == 0:
                return Signal(SEARCH, 'loop_steps', d, c, g)
            return Signal(LOOP, 'continue', d, c, g)

    def cache_put(self, key, value):
        """Store an immutable copy; False (nothing stored) if it does not fit."""
        self._open()
        if type(key) is not str or not 0 < len(key.encode()) <= 128:
            raise ValueError('cache key')
        frozen = _freeze(value)
        size = len(key.encode()) + _value_bytes(frozen)
        with self._mutating():
            old = self._cache.get(key)
            old_size = 0 if old is None else old[1]
            self._meter.release(old_size)
            try:
                self._meter.hold(size)
            except _Exhausted:
                self._meter.hold(old_size)
                return False
            self._cache[key] = (frozen, size)
            return True

    def cache_get(self, key, default=None):
        self._open()
        item = self._cache.get(key)
        return default if item is None else _thaw(item[0])

    def propose(self, proof):
        """Hold an externally proposed, unchecked proof as the candidate.
        False if it does not fit in the workspace. Checked only at publish."""
        self._open()
        if self._report is not None:
            raise ValueError('search already ran')
        proof = _copy_proof(proof)
        size = sum(_node_bytes(n) for n in proof)
        with self._mutating():
            try:
                self._meter.hold(size)
            except _Exhausted:
                return False
            self._proof = proof
            depth = _proof_depth(proof)
            self._meter.depth = max(self._meter.depth, depth)
            if depth > self._meter.budget.depth:
                self._report = SearchReport(UNKNOWN, 'depth', self._meter.usage())
            else:
                self._report = SearchReport(CANDIDATE, 'proposed', self._meter.usage())
            return True

    def search(self, *, fair_every=0, base_score=0.0, poll=None):
        """Budgeted forward search on the captured snapshot.

        Candidates are legal rule applications, ID = rule index. Order is the
        latest valid step's scores (``base_score`` for IDs it did not score),
        ties to the lower ID; with no scores, or on every ``fair_every``-th
        firing, the longest-waiting candidate fires (fair order). Every legal
        candidate stays in the agenda. ``poll()`` is called before each firing;
        a truthy result cancels. Returns the speculative ``SearchReport``.
        """
        self._open()
        if self._report is not None:
            raise ValueError('search already ran')
        if type(fair_every) is not int or fair_every < 0:
            raise ValueError('fair_every must be a nonnegative int')
        base = _real(base_score, 'base_score')
        if poll is not None and not callable(poll):
            raise ValueError('poll must be callable')
        with self._mutating():
            self._run_search(fair_every, base, poll)
        return self._report

    def _run_search(self, fair_every, base, poll):
        m = self._meter
        try:
            status, reason, proof = self._forward(fair_every, base, poll, m)
        except _Exhausted as e:
            status, reason, proof = UNKNOWN, e.counter, ()
        if reason == 'cancelled':
            self._discard('cancelled')
            self._report = SearchReport(UNKNOWN, 'cancelled', m.usage())
            return
        if status == CANDIDATE:
            try:
                m.hold(sum(_node_bytes(n) for n in proof))
            except _Exhausted:
                status, reason, proof = UNKNOWN, 'workspace_bytes', ()
        self._proof = proof
        self._report = SearchReport(status, reason, m.usage())

    def _forward(self, fair_every, base, poll, m):
        snap, query = self._snap, self._query
        rules = snap.rules
        limit = m.budget.depth
        scores = dict(self._logits) if self._logits else None
        if scores is None:
            self._fallback = True

        temp_hold = [0]   # search tables are released when the search ends

        def hold(n):
            m.hold(n)
            temp_hold[0] += n
        try:
            derived = {}
            for a in snap.facts:
                hold(8 * (len(a) + 1))
                derived[a] = 0
            support, waiting, by_head, missing, agenda = {}, {}, {}, {}, {}
            tick = 0
            for i, (head, body) in enumerate(rules):
                m.charge('rule_visits')
                hold(16)
                by_head.setdefault(head, []).append(i)
                need = {a for a in body if a not in derived}
                missing[i] = len(need)
                for a in need:
                    hold(8)
                    waiting.setdefault(a, []).append(i)
                if not need and head not in derived:
                    agenda[i] = tick
            if query in derived:
                return CANDIDATE, 'fact', ((query, -1, ()),)
            truncated = set()
            firings = 0
            while True:
                if poll is not None and poll():
                    self._cancel_requested = True
                if self._cancel_requested:
                    return UNKNOWN, 'cancelled', ()
                if not agenda:
                    if any(rules[i][0] not in derived for i in truncated):
                        return UNKNOWN, 'depth', ()
                    return NONDERIVED, 'saturated', ()
                m.charge('rule_visits')
                fair = scores is None or (fair_every and (firings + 1) % fair_every == 0)
                if fair:
                    pick = min(agenda, key=lambda i: (agenda[i], i))
                else:
                    pick = max(agenda, key=lambda i: (scores.get(i, base), -i))
                del agenda[pick]
                firings += 1
                head, body = rules[pick]
                d = 1 + max(derived[b] for b in body)
                if d > limit:
                    truncated.add(pick)
                    continue
                hold(8 * (len(head) + 1))
                derived[head] = d
                support[head] = pick
                m.depth = max(m.depth, d)
                for j in by_head[head]:
                    if j != pick and j in agenda:
                        m.charge('rule_visits')
                        del agenda[j]
                if head == query:
                    return CANDIDATE, 'proof', _extract(rules, support, query)
                tick += 1
                for j in waiting.pop(head, ()):
                    m.charge('rule_visits')
                    missing[j] -= 1
                    if missing[j] == 0 and rules[j][0] not in derived:
                        agenda[j] = tick
        finally:
            m.release(temp_hold[0])

    # ---- publication

    def publish(self, snapshot, tip, *, restart=False, fair_every=0, poll=None):
        """Publish against the caller's *current* trusted snapshot and tip.

        Returns an ``Outcome`` and closes the transaction. Invalid arguments
        raise ValueError and leave the transaction open and unchanged.
        """
        self._open()
        snap, key = _capture(snapshot, tip)
        if type(restart) is not bool or type(fair_every) is not int or fair_every < 0:
            raise ValueError('restart or fair_every')
        if poll is not None and not callable(poll):
            raise ValueError('poll must be callable')
        if self._report is None:
            raise ValueError('nothing to publish: call search or propose first')
        with self._mutating():
            if not self._coherent(snap, key):
                if not restart:
                    return self._finish(UNKNOWN, 'stale', self._snap, self._key, ())
                self._rebase(snap, key)
                self._run_search(fair_every, 0.0, poll)
                if self._closed:
                    return self._outcome(UNKNOWN, 'cancelled', self._snap, self._key, ())
                if not self._coherent(snap, key):   # serialized use: cannot happen
                    return self._finish(UNKNOWN, 'stale', self._snap, self._key, ())
            report = self._report
            if report.status == UNKNOWN:
                return self._finish(UNKNOWN, report.reason, snap, key, ())
            if report.status == NONDERIVED:
                return self._finish(NONDERIVED, report.reason, snap, key, ())
            try:
                self._meter.charge('proof_checks')
            except _Exhausted:
                return self._finish(UNKNOWN, 'proof_checks', snap, key, ())
            proof = self._proof
            if valid(self._query) and verify(snap, snap.identity, self._query, proof,
                                             max(1, len(proof))):
                return self._finish(VERIFIED, report.reason, snap, key, proof)
            return self._finish(UNKNOWN, 'check failed', snap, key, ())

    def _coherent(self, snap, key):
        own = self._snap
        return key == self._key and snap.facts == own.facts and snap.rules == own.rules

    def _rebase(self, snap, key):
        self._clear()
        self._snap, self._key = snap, key
        self._report = None
        self._restarts += 1

    def _outcome(self, status, reason, snap, key, proof):
        return Outcome(status, reason, self._request_id, key[2], key[1], key[0],
                       self._query, proof, self._meter.usage(), self._restarts, self._fallback)

    def _finish(self, status, reason, snap, key, proof):
        out = self._outcome(status, reason, snap, key, proof)
        self._discard('published')
        return out


def begin(snapshot, tip, request_id, query, budget, *, memory=None):
    return Transaction(snapshot, tip, request_id, query, budget, memory=memory)


def _extract(rules, support, query):
    """Bottom-up proof of ``query`` from the support map (iterative DFS)."""
    nodes, index = [], {}
    stack = [(query, False)]
    while stack:
        a, expanded = stack.pop()
        if a in index:
            continue
        r = support.get(a, -1)
        body = rules[r][1] if r >= 0 else ()
        if expanded or not body:
            index[a] = len(nodes)
            nodes.append((a, r, tuple(index[b] for b in body)))
        else:
            stack.append((a, True))
            stack.extend((b, False) for b in reversed(body) if b not in index)
    return tuple(nodes)
