"""Independent evidence check for an already validated finite ground Horn Query.

The caller supplies the complete original integer-atom input, not a slice.
This is neither a grounding validator nor a wall-clock/memory limit.
"""
from reproduction.horn_budget_solver import Meter, Stop


def check_original(query, positive, certificate, cap):
    """Return (status, check ticks). INVALID rejects evidence, never a query.

    Charge entry, each proof ID or cut member, each rule head scanned for
    a cut, and every inspected premise. No search state or index is reused.
    """
    if type(cap) is not int or cap < 0:
        raise ValueError("nonnegative integer check budget required")
    meter = Meter(cap)
    meter.phase = "check"
    try:
        accepted = _validate(query, positive, certificate, meter.tick)
    except Stop:
        return "UNKNOWN", meter.used
    if not accepted:
        return "INVALID", meter.used
    return ("VERIFIED" if positive else "NONDERIVED"), meter.used


def _validate(q, positive, cert, tick):
    tick()
    if positive is True:
        if type(cert) not in (list, tuple):
            return False
        reached = set()
        for i in cert:
            tick()
            if type(i) is not int or not 0 <= i < len(q.rules):
                return False
            head, body = q.rules[i]
            for atom in body:
                tick()
                if atom not in q.facts and atom not in reached:
                    return False
            reached.add(head)
        return q.goal in q.facts or q.goal in reached

    if positive is not False or type(cert) not in (set, frozenset):
        return False
    for atom in cert:
        tick()
        if type(atom) is not int or atom in q.facts:
            return False
    if q.goal not in cert:
        return False
    for head, body in q.rules:
        tick()
        if head not in cert:
            continue
        for atom in body:
            tick()
            if atom in cert:
                break
        else:
            return False  # Includes an empty body: no premise blocks it.
    return True
