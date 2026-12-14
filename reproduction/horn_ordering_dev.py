"""Private finite-Horn order diagnostic; no model, callbacks, or cache.

The caller supplies a validated immutable solver Query. Order plans are local to
that exact object; all known producer buckets must be represented. Logical ticks
are capped; this is not a wall-clock, external-input or Python-byte contract.
"""
from dataclasses import dataclass

from reproduction import horn_budget_solver as solver
from reproduction.horn_original_check import check_original


@dataclass(frozen=True)
class OrderPlan:
    query: solver.Query
    rows: tuple  # ((head, (ordered original rule IDs...)), ...)


class _InvalidOrder(Exception):
    pass


_NO_ORDER = object()


def _validated_order(q, producers, plan, meter):
    meter.tick()  # plan identity and shape
    if (type(plan) is not OrderPlan or plan.query is not q
            or type(plan.rows) is not tuple or len(plan.rows) != len(producers)):
        raise _InvalidOrder
    checked = {}
    for row in plan.rows:
        meter.tick()  # one head and its bucket shape
        if type(row) is not tuple or len(row) != 2:
            raise _InvalidOrder
        head, ordered = row
        if type(head) is not int or head in checked:
            raise _InvalidOrder
        original = producers.get(head)
        if original is None or type(ordered) is not tuple or len(ordered) != len(original):
            raise _InvalidOrder
        left = set()
        for rid in original:
            meter.tick()
            left.add(rid)
        for rid in ordered:
            meter.tick()
            if type(rid) is not int or rid not in left:
                raise _InvalidOrder
            left.remove(rid)
        if left:
            raise _InvalidOrder
        checked[head] = ordered
    return checked


def _synthetic_plan(q, producers, meter, *, abstain):
    """Charge a finite test-only ordering, not a calibrated score."""
    meter.tick()  # enter the score stage
    rows = []
    for head, original in producers.items():
        meter.tick()  # read one producer bucket
        keys = []
        for rid in original:
            meter.tick()  # one synthetic key; original IDs are increasing
            keys.append(-rid)
        ordered = []
        for key in reversed(keys):
            meter.tick()  # emit one ID in increasing synthetic-key order
            ordered.append(-key)
        rows.append((head, tuple(ordered)))
    meter.tick()  # decide whether to offer the complete order
    return None if abstain else OrderPlan(q, tuple(rows))


def run(q, cap, *, plan=_NO_ORDER):
    """Both arms pay for the same original-rule verification and evidence export."""
    return _run(q, cap, plan, None)


def run_score_receipt(q, cap, *, mode):
    """Private-lane accounting probe; no external scorer or supplied costs.

    `ignore` and `apply` pay the same synthetic score and order validation.
    `abstain` pays for scoring, then selects the initial canonical search.
    """
    if type(mode) is not str or mode not in ("no_score", "ignore", "apply", "abstain"):
        raise ValueError("unknown synthetic scoring mode")
    return _run(q, cap, _NO_ORDER, mode)


def _run(q, cap, plan, score_mode):
    if type(q) is not solver.Query or type(cap) is not int or cap < 0:
        raise ValueError("validated query and nonnegative integer cap required")
    m = solver.Meter(cap)
    m.costs.update(order=0, original_check=0, export=0)
    if score_mode is not None:
        m.costs["score"] = 0
    score_status = "not_requested" if score_mode == "no_score" else "not_started"
    status, stop, evidence = "UNKNOWN", "", None
    try:
        producers, _, _ = solver._prepare_index(q, m, build_forward=False)
        checked = None
        if score_mode not in (None, "no_score"):
            m.phase = "score"
            score_status = "incomplete"
            offered = _synthetic_plan(q, producers, m, abstain=score_mode == "abstain")
            if offered is None:
                score_status = "abstained"
            else:
                score_status = "scored"
                plan = offered
        if plan is not _NO_ORDER:
            m.phase = "order"
            checked = _validated_order(q, producers, plan, m)
            if score_mode == "ignore":
                checked = None
        m.phase = "search"
        yes, cert = solver._suspended(q, producers, m, False, checked)
        m.phase = "check"
        if not solver.verify(q, producers, yes, cert, m):
            stop = "index_check_rejected"
        else:
            m.phase = "original_check"
            verified, spent = check_original(q, yes, cert, cap - m.used)
            for _ in range(spent):
                m.tick()
            if verified == "UNKNOWN":
                stop = "original_check"
            elif verified != ("VERIFIED" if yes else "NONDERIVED"):
                stop = "original_check_rejected"
            else:
                m.phase = "export"
                for _ in cert:
                    m.tick()
                evidence = tuple(cert) if yes else frozenset(cert)
                status = verified
    except _InvalidOrder:
        stop = "invalid_order"
    except solver.Stop:
        stop = m.phase
    result = dict(status=status, stop=stop, evidence=evidence, used=m.used, **m.costs)
    if score_mode is not None:
        result.update(score_mode=score_mode, score_status=score_status)
    return result


def run_zero_rule_route_receipt(q, cap):
    """Development-only receipt contrasting zero-rule routing and scored abstention.

    This is a synthetic policy probe, not a model-domain predicate or production
    route. The zero-rule controls use the existing checked exact path; the
    nonempty-rules control always offers the existing synthetic abstention.
    """
    if type(q) is not solver.Query or type(cap) is not int or cap < 0:
        raise ValueError("validated query and nonnegative integer cap required")
    meter = solver.Meter(cap)
    meter.phase = "route_ticks"
    meter.costs.update(route_ticks=0)
    try:
        meter.tick()
        has_rules = bool(q.rules)
        meter.tick()
        initial_fact = q.goal in q.facts
    except solver.Stop:
        return dict(status="UNKNOWN", stop="route", evidence=None, used=meter.used,
                    route="unclassified", score=0, score_mode=None, score_status="not_started",
                    order=0, original_check=0, export=0, **meter.costs)

    if has_rules:
        route, mode = "synthetic_score_probe", "abstain"
    elif initial_fact:
        route, mode = "direct_initial_fact", "no_score"
    else:
        route, mode = "pre_score_domain_rejected", "no_score"
    # Declining the score does not settle the Horn query. The unchanged
    # symbolic control still uses only the unspent part of the total cap.
    outcome = run_score_receipt(q, cap - meter.used, mode=mode)
    outcome["used"] += meter.used
    return dict(outcome, route=route, route_ticks=meter.used)
