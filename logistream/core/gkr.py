"""GKR (#86): generative knowledge with typed, bitemporal time dependence.

K(q, t_valid, t_known) = Eval(q, B_asof, E_asof, R_v, X_v, C)

* B: base facts, E: events, R: versioned rules, X: exceptions, C: explicit
  context (calendar, time zone, policies). Nothing reads a wall clock: every
  query names both the valid time and the knowledge time.
* Representation kind (this module) is orthogonal to trust (#71,
  rust/semantic-kernel/src/epistemic.rs). Inputs carry the #71 `Status`
  names; a derived answer is at most `Inferred` and never `Verified`.
* Missing data, conflicts, unknown time, unknown exceptions and exhausted
  budgets yield UNKNOWN. The absence of a recorded event is not evidence that
  it did not happen: without an explicit completeness declaration an
  event-based answer is CONDITIONAL on "no unrecorded events".

Synthetic data only. See docs/gkr.md. Stdlib only, deterministic.
"""
from dataclasses import dataclass, field
from datetime import date, timedelta
import re

VALUE, CONDITIONAL, UNKNOWN = "VALUE", "CONDITIONAL", "UNKNOWN"
# #71 `Status` names, strongest first. Refuted inputs are never used.
STATUS_ORDER = ("Verified", "Observed", "Reported", "Inferred", "Hypothesis", "Unknown")
INPUT_STATUSES = frozenset(STATUS_ORDER) | {"Refuted"}
KINDS = ("BaseHistorical", "Event", "Derived", "DynamicObservation", "Predictive",
         "Rule", "Exception", "MaterializedView")
NAME = re.compile("[a-z][a-z0-9_]{0,31}")
TZ = re.compile(r"[A-Za-z_]+(/[A-Za-z_]+)*|UTC[+-][0-9]{2}:[0-9]{2}")


def _zone_offset_minutes(label, *, allow_symbolic=False, what="time zone"):
    """Known UTC offset in minutes; None for opaque date-only zone labels."""
    if type(label) is not str or not TZ.fullmatch(label):
        raise ValueError("invalid " + what)
    if label == "UTC":
        return 0
    if ":" not in label:
        if allow_symbolic:
            return None
        raise ValueError("explicit UTC or fixed UTC offset required")
    hours, minutes = map(int, label[4:].split(":"))
    magnitude = 60 * hours + minutes
    # UTC-00:00 does not assert a known fixed offset.
    if minutes >= 60 or magnitude > 14 * 60 or label == "UTC-00:00":
        raise ValueError("unsupported fixed offset")
    return -magnitude if label[3] == "-" else magnitude


def _date(value, what):
    if type(value) is not date:  # rejects datetime (naive or not) and strings
        raise ValueError(what + " must be a datetime.date")


def _name(value, what):
    if type(value) is not str or not NAME.fullmatch(value):
        raise ValueError("invalid " + what)


@dataclass(frozen=True)
class Context:
    """Explicit evaluation context. No field has a hidden default clock."""
    tz: str
    calendar: str = "gregorian"
    leap_birthday: str = "feb28"   # completed-years policy for 29 Feb births

    def __post_init__(self):
        _zone_offset_minutes(self.tz, allow_symbolic=True)
        if self.calendar != "gregorian":
            raise ValueError("unsupported calendar")
        if self.leap_birthday not in ("feb28", "mar1"):
            raise ValueError("invalid leap-birthday policy")


@dataclass(frozen=True)
class Record:
    """Common header. `known_at` is transaction time; `tz` interprets dates."""
    rid: str
    entity: str
    known_at: date
    tz: str
    evidence: str
    status: str

    def _check(self):
        if type(self.rid) is not str or not self.rid or len(self.rid) > 64:
            raise ValueError("invalid record id")
        if type(self.entity) is not str or not self.entity:
            raise ValueError("invalid entity")
        _date(self.known_at, "known_at")
        _zone_offset_minutes(self.tz, allow_symbolic=True, what="record time zone")
        if type(self.evidence) is not str or not self.evidence:
            raise ValueError("every record cites evidence")
        if self.status not in INPUT_STATUSES:
            raise ValueError("unknown #71 status")


@dataclass(frozen=True)
class Fact(Record):
    """BaseHistorical / DynamicObservation value on [valid_from, valid_to)."""
    attribute: str = ""
    value: object = None
    valid_from: date = None
    valid_to: date = None
    kind: str = "BaseHistorical"

    def __post_init__(self):
        self._check()
        _name(self.attribute, "attribute")
        _date(self.valid_from, "valid_from")
        if self.valid_to is not None:
            _date(self.valid_to, "valid_to")
            if self.valid_to <= self.valid_from:
                raise ValueError("empty validity interval")
        if self.kind not in ("BaseHistorical", "DynamicObservation"):
            raise ValueError("facts are BaseHistorical or DynamicObservation")


@dataclass(frozen=True)
class Event(Record):
    kind_name: str = ""
    at: date = None
    payload: tuple = ()          # sorted (key, value) pairs

    def __post_init__(self):
        self._check()
        _name(self.kind_name, "event kind")
        _date(self.at, "event time")
        if type(self.payload) is not tuple or any(
                type(pair) is not tuple or len(pair) != 2 or type(pair[0]) is not str
                for pair in self.payload):
            raise ValueError("payload must contain (string key, value) pairs")
        try:
            hash(self.payload)
        except TypeError as exc:
            raise ValueError("event values must be hashable") from exc
        keys = [key for key, _ in self.payload]
        if keys != sorted(set(keys)):
            raise ValueError("payload keys must be sorted and unique")

    def get(self, key):
        return dict(self.payload).get(key)


@dataclass(frozen=True)
class Rule(Record):
    """Versioned rule. `function` names a vetted evaluator in RULES; rules
    never carry code. Formal correctness of a rule is not real-world validity."""
    attribute: str = ""
    function: str = ""
    version: int = 0
    effective_from: date = None

    def __post_init__(self):
        self._check()
        _name(self.attribute, "attribute")
        if self.entity != "*":
            raise ValueError("rules require global entity '*'")
        if self.function not in RULES:
            raise ValueError("unknown rule function")
        if type(self.version) is not int or self.version < 1:
            raise ValueError("invalid rule version")
        _date(self.effective_from, "effective_from")


@dataclass(frozen=True)
class RuleException(Record):
    """Overrides a rule's answer for one entity on [valid_from, valid_to)."""
    attribute: str = ""
    value: object = None
    valid_from: date = None
    valid_to: date = None

    def __post_init__(self):
        self._check()
        _name(self.attribute, "attribute")
        _date(self.valid_from, "valid_from")
        _date(self.valid_to, "valid_to")
        if self.valid_to <= self.valid_from:
            raise ValueError("empty exception interval")


@dataclass(frozen=True)
class Completeness(Record):
    """Declares that every event of `kinds` for the entity on or before
    `through` is recorded. Only this licenses a closed-world reading."""
    kinds: tuple = ()
    through: date = None

    def __post_init__(self):
        self._check()
        if type(self.kinds) is not tuple or not self.kinds:
            raise ValueError("invalid kinds")
        for k in self.kinds:
            _name(k, "event kind")
        _date(self.through, "through")
        if self.through > self.known_at:
            raise ValueError("completeness cannot be declared for a future date")


@dataclass(frozen=True)
class Retraction(Record):
    """Withdraws a record from views known at or after `known_at`. The
    retracted record stays in the log (raw records are never deleted)."""
    target: str = ""

    def __post_init__(self):
        self._check()
        if type(self.target) is not str or not self.target:
            raise ValueError("invalid target")


class Store:
    """Append-only bitemporal log. Transaction time must not go backwards."""

    def __init__(self):
        self.log = []
        self._ids = {}

    def append(self, record):
        if not isinstance(record, Record) or type(record) is Record:
            raise ValueError("unsupported record")
        if record.rid in self._ids:
            raise ValueError("duplicate record id")
        if self.log and record.known_at < self.log[-1].known_at:
            raise ValueError("transaction time went backwards")
        if type(record) is Retraction:
            target = self._ids.get(record.target)
            if target is None or type(target) is Retraction:
                raise ValueError("retraction target missing")
            if target.entity != record.entity:
                raise ValueError("retraction entity mismatch")
        self._ids[record.rid] = record
        self.log.append(record)

    def _snapshot(self, t_known):
        """Keep withdrawal evidence until evaluation selects relevant inputs."""
        _date(t_known, "t_known")
        rows, withdrawals = [], {}
        for r in self.log:
            if r.known_at > t_known:
                break
            if type(r) is not Retraction:
                rows.append(r)
            elif r.status != "Refuted":
                withdrawals.setdefault(r.target, []).append(r)
        return tuple(rows), withdrawals

    def asof(self, t_known):
        """Structural view only; use evaluate for trust, time zones and assumptions."""
        rows, withdrawals = self._snapshot(t_known)
        return tuple(r for r in rows if r.rid not in withdrawals)


@dataclass(frozen=True)
class Query:
    entity: str
    attribute: str
    t_valid: date
    t_known: date
    context: Context

    def __post_init__(self):
        if type(self.entity) is not str or not self.entity:
            raise ValueError("invalid entity")
        _name(self.attribute, "attribute")
        _date(self.t_valid, "t_valid (no implicit clock)")
        _date(self.t_known, "t_known (no implicit clock)")
        if type(self.context) is not Context:
            raise ValueError("explicit context required")


@dataclass(frozen=True)
class Result:
    status: str                      # VALUE / CONDITIONAL / UNKNOWN
    value: object = None
    reason: str = ""
    assumptions: tuple = ()
    deps: tuple = ()                 # record ids the answer depends on
    rule: tuple = ()                 # (rule id, version) if derived
    trust: str = "Unknown"           # #71 Status name; derived is at most Inferred
    kind: str = "Derived"


class Budget:
    def __init__(self, limit):
        if type(limit) is not int or limit < 0:
            raise ValueError("invalid budget")
        self.left = limit

    def take(self, n=1):
        self.left -= n
        return self.left >= 0


def _weakest(statuses):
    ranks = [STATUS_ORDER.index(s) for s in statuses]
    return STATUS_ORDER[max(ranks)] if ranks else "Unknown"


def _derived_trust(statuses):
    """A derived value is never stronger than Inferred nor its weakest input."""
    return STATUS_ORDER[max(STATUS_ORDER.index("Inferred"), STATUS_ORDER.index(_weakest(statuses)))]


@dataclass
class _Env:
    view: tuple
    q: Query
    budget: Budget
    withdrawals: dict
    deps: list = field(default_factory=list)
    statuses: list = field(default_factory=list)
    assumptions: list = field(default_factory=list)

    def use(self, record):
        self.deps.append(record.rid)
        self.statuses.append(record.status)
        if record.status == "Hypothesis":
            self.assumptions.append("hypothetical input " + record.rid)

    def tz_ok(self, record):
        return record.tz == self.q.context.tz


class _Stop(Exception):
    def __init__(self, reason):
        super().__init__(reason)
        self.reason = reason


def _scan(env, records, relevant=None):
    if not env.budget.take(len(records)):
        raise _Stop("budget exhausted")
    for r in records:
        if r.status == "Refuted":
            continue
        if not env.tz_ok(r):
            raise _Stop("record %s uses time zone %s; no conversion is defined" % (r.rid, r.tz))
        if relevant is not None and not relevant(r):
            continue
        if r.rid in env.withdrawals:
            for withdrawal in env.withdrawals[r.rid]:
                if not env.budget.take():
                    raise _Stop("budget exhausted")
                if withdrawal.rid not in env.deps:
                    env.use(withdrawal)
                if not env.tz_ok(withdrawal):
                    raise _Stop("retraction %s uses time zone %s; no conversion is defined"
                                % (withdrawal.rid, withdrawal.tz))
            continue
        yield r


_UNSUPPORTED_FACT_KEY = object()
# CPython's lowest nonzero decimal conversion limit is 640 digits.
# Keep ordinary version messages byte-identical and use a bounded, stable
# diagnostic above that fixed boundary, regardless of process settings.
_SMALL_DECIMAL_VERSION = 10**640


def _fact_key(value, depth=0):
    """Type-sensitive equality for the local immutable replay value subset."""
    if depth > 8:
        return _UNSUPPORTED_FACT_KEY
    typ = type(value)
    if any(typ is allowed for allowed in (str, bool, int, date, type(None))):
        return typ, value
    if typ is tuple:
        items = tuple(_fact_key(item, depth + 1) for item in value)
        if all(item is not _UNSUPPORTED_FACT_KEY for item in items):
            return typ, items
    return _UNSUPPORTED_FACT_KEY


def _fact(env, attribute, at=None):
    """Single base value valid at `at` (default t_valid). Conflict -> UNKNOWN."""
    at = env.q.t_valid if at is None else at
    rows = [r for r in env.view if type(r) is Fact and r.entity == env.q.entity and r.attribute == attribute]
    rows = list(_scan(env, rows, lambda r: r.valid_from <= at and (r.valid_to is None or at < r.valid_to)))
    if not rows:
        raise _Stop("no %s known for %s" % (attribute, at.isoformat()))
    keys = [_fact_key(r.value) for r in rows]
    if any(key is _UNSUPPORTED_FACT_KEY for key in keys):
        # Preserve the existing comparison for other local Python values
        # while a failed display must not produce a value or escape Eval.
        try:
            keys = [repr(r.value) for r in rows]
        except (ValueError, RecursionError):
            raise _Stop("cannot compare fact values for " + attribute) from None
    if len(set(keys)) > 1:
        raise _Stop("conflicting %s: %s" % (attribute, ", ".join(sorted(r.rid for r in rows))))
    for r in rows:
        env.use(r)
    if len({r.kind for r in rows}) != 1:
        raise _Stop("ambiguous fact kind for " + attribute)
    return rows[0]


def _events(env, kinds, since=None):
    """Events of `kinds` on (since, t_valid]; flags open-world reading."""
    t = env.q.t_valid
    rows = [r for r in env.view if type(r) is Event and r.entity == env.q.entity and r.kind_name in kinds]
    rows = list(_scan(env, rows, lambda r: r.at <= t and (since is None or r.at > since)))
    rows.sort(key=lambda r: r.at)  # stable: same-day events keep registration order
    for r in rows:
        env.use(r)
    covered = set()
    decls = [c for c in env.view if type(c) is Completeness and c.entity == env.q.entity
             and c.through >= t and set(c.kinds) & set(kinds)]
    for c in _scan(env, decls):
        covered |= set(c.kinds) & set(kinds)
        env.use(c)
    if covered != set(kinds):
        env.assumptions.append("no unrecorded %s events up to %s" % (
            "/".join(sorted(set(kinds) - covered)), t.isoformat()))
    return rows


# ---- vetted rule functions -------------------------------------------------

def completed_years(birth, t, policy):
    """Completed years ("満年齢") at date t; None before birth."""
    if t < birth:
        return None
    years = t.year - birth.year
    month, day = birth.month, birth.day
    if (month, day) == (2, 29) and not _leap(t.year):
        month, day = (2, 28) if policy == "feb28" else (3, 1)
    if (t.month, t.day) < (month, day):
        years -= 1
    return years


def _leap(y):
    return y % 4 == 0 and (y % 100 != 0 or y % 400 == 0)


def _age(env):
    birth = _fact(env, "birth_date").value
    if type(birth) is not date:
        raise _Stop("birth_date is not a date")
    years = completed_years(birth, env.q.t_valid, env.q.context.leap_birthday)
    if years is None:
        raise _Stop("query time precedes birth")
    return years


def _tenure(env):
    """Days employed up to and excluding t_valid (hire day counts, leave day not)."""
    rows = _events(env, ("hire", "leave"))
    total, start = 0, None
    for e in rows:
        if e.kind_name == "hire":
            if start is not None:
                raise _Stop("hire while employed: " + e.rid)
            start = e.at
        else:
            if start is None:
                raise _Stop("leave while not employed: " + e.rid)
            total += (e.at - start).days
            start = None
    if start is not None:
        total += (env.q.t_valid - start).days
    return total


def _contract(env):
    """'active' / 'inactive' at t_valid from sign/renew(term_days)/cancel."""
    rows = _events(env, ("sign", "renew", "cancel"))
    end, cancelled = None, False
    for e in rows:
        if e.kind_name == "cancel":
            if end is None or cancelled or e.at >= end:
                raise _Stop("cancel without active contract: " + e.rid)
            end, cancelled = e.at, True
            continue
        term = e.get("term_days")
        if type(term) is not int or term <= 0:
            raise _Stop("invalid term in " + e.rid)
        if e.kind_name == "sign":
            if end is not None and e.at < end:
                raise _Stop("sign while active: " + e.rid)
            start, cancelled = e.at, False
        else:
            if end is None or cancelled or e.at > end:
                raise _Stop("renewal of a lapsed contract: " + e.rid)
            start = end
        if term > (date.max - start).days:
            raise _Stop("contract end outside date range: " + e.rid)
        end = start + timedelta(days=term)
    return "active" if end is not None and env.q.t_valid < end else "inactive"


def _stock(env):
    """Initial count (a fact) plus all receive/ship events after it."""
    rows = [r for r in env.view if type(r) is Fact and r.entity == env.q.entity
            and r.attribute == "initial_stock"]
    rows = list(_scan(env, rows, lambda r: r.valid_from <= env.q.t_valid))
    if not rows:
        raise _Stop("no initial stock before query time")
    base = max(rows, key=lambda r: (r.valid_from, r.rid))
    initial = _fact(env, "initial_stock", base.valid_from).value
    if type(initial) is not int or initial < 0:
        raise _Stop("invalid initial stock")
    level = initial
    for e in _events(env, ("receive", "ship"), since=base.valid_from):
        qty = e.get("qty")
        if type(qty) is not int or qty <= 0:
            raise _Stop("invalid quantity in " + e.rid)
        level += qty if e.kind_name == "receive" else -qty
        if level < 0:
            raise _Stop("stock below zero at " + e.rid)
    return level


def _spouse(env):
    """Partner at t_valid from marry/divorce events, or 'none'."""
    partner = None
    for e in _events(env, ("marry", "divorce")):
        other = e.get("partner")
        if type(other) is not str or not other:
            raise _Stop("missing partner in " + e.rid)
        if e.kind_name == "marry":
            if partner is not None:
                raise _Stop("marry while married: " + e.rid)
            partner = other
        else:
            if partner != other:
                raise _Stop("divorce from a non-spouse: " + e.rid)
            partner = None
    return partner if partner is not None else "none"


RULES = {"completed_years": _age, "tenure_days": _tenure, "contract_status": _contract,
         "stock_level": _stock, "spouse": _spouse}


# ---- evaluation ------------------------------------------------------------

def _rule(env):
    """Latest rule version for the attribute effective at t_valid and known at t_known."""
    q = env.q
    rules = list(_scan(env, [r for r in env.view if type(r) is Rule and r.attribute == q.attribute]))
    live = [r for r in rules if r.effective_from <= q.t_valid]
    if not live:
        return None, bool(rules)
    top = max(r.version for r in live)
    chosen = [r for r in live if r.version == top]
    if len(chosen) != 1:
        if top < _SMALL_DECIMAL_VERSION:
            raise _Stop("ambiguous rule version %d" % top)
        raise _Stop("ambiguous large rule version: " + ", ".join(sorted(r.rid for r in chosen)))
    return chosen[0], True


def evaluate(store, q, budget=10_000):
    """Eval(q, B_asof, E_asof, R_v, X_v, C). Never raises for missing or
    inconsistent knowledge: those return UNKNOWN with a reason."""
    if type(store) is not Store or type(q) is not Query:
        raise ValueError("store and query required")
    # t_valid after t_known is allowed (e.g. age on a future date); it is a
    # projection from what was known, not a Predictive model of the world.
    rows, withdrawals = store._snapshot(q.t_known)
    env = _Env(rows, q, Budget(budget), withdrawals)
    rule = None
    try:
        rule, exists = _rule(env)
        if rule is None:
            if exists:
                raise _Stop("no rule version effective at " + q.t_valid.isoformat())
            fact = _fact(env, q.attribute)
            value, kind = fact.value, fact.kind
        else:
            env.use(rule)
            kind = "Derived"
            overrides = [x for x in env.view if type(x) is RuleException
                         and x.entity == q.entity and x.attribute == q.attribute]
            exc = list(_scan(env, overrides, lambda x: x.valid_from <= q.t_valid < x.valid_to))
            if len(exc) > 1:
                raise _Stop("overlapping exceptions: " + ", ".join(sorted(x.rid for x in exc)))
            if exc:
                env.use(exc[0])
                value = exc[0].value
            else:
                value = RULES[rule.function](env)
        # A missing override must not silently fall back to the rule either.
        if value is None:
            raise _Stop("missing value for " + q.attribute)
    except _Stop as stop:
        return Result(UNKNOWN, reason=stop.reason, deps=tuple(env.deps),
                      rule=(rule.rid, rule.version) if rule else ())
    trust = _derived_trust(env.statuses) if kind == "Derived" else _weakest(env.statuses)
    status = CONDITIONAL if env.assumptions else VALUE
    return Result(status, value, "", tuple(env.assumptions), tuple(env.deps),
                  (rule.rid, rule.version) if rule else (), trust, kind)
