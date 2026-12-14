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


def run(q, cap, *, plan=_NO_ORDER):
    """Both arms pay for the same original-rule verification and evidence export."""
    if type(q) is not solver.Query or type(cap) is not int or cap < 0:
        raise ValueError("validated query and nonnegative integer cap required")
    m = solver.Meter(cap)
    m.costs.update(order=0, original_check=0, export=0)
    status, stop, evidence = "UNKNOWN", "", None
    try:
        producers, _, _ = solver._prepare_index(q, m, build_forward=False)
        checked = None
        if plan is not _NO_ORDER:
            m.phase = "order"
            checked = _validated_order(q, producers, plan, m)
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
    return dict(status=status, stop=stop, evidence=evidence, used=m.used, **m.costs)
