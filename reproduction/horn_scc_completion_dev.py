"""Development-only #204 checkpoint; not a performance measurement.

D (off), the closed wait-cone control, and the SCC-gated checkpoint use
the same wait/resume search, FIFO and original-evidence verifier. A tick
is a logical event, not a time or memory allowance.
"""
from reproduction.horn_budget_solver import Meter, Stop, _suspended, make_index
from reproduction.horn_original_check import check_original


def _closed_wait_cone(q, producers, proven, blocked_on, meter, *, scc):
    # Choose exactly the currently unmet premise of each alternative. A rule
    # that has not yet blocked, has resumed, or is empty is not ruled out.
    seen = {q.goal}
    todo = [q.goal]
    reverse = {q.goal: []} if scc else None
    while todo:
        meter.tick()
        head = todo.pop()
        for rid in producers.get(head, ()):
            meter.tick()
            atom = blocked_on.get(rid)
            if atom is None or atom in proven or atom in q.facts:
                return None
            if atom not in seen:
                seen.add(atom)
                todo.append(atom)
            if scc:
                meter.tick()
                reverse.setdefault(atom, []).append(head)
    if not scc:
        return seen

    # All seen vertices are reachable from the goal. Those that can reach the
    # goal in return form precisely its SCC. A proper SCC subset has an outgoing
    # chosen dependency, so it cannot serve as this checkpoint's closed cut.
    back = {q.goal}
    todo = [q.goal]
    while todo:
        meter.tick()
        for head in reverse[todo.pop()]:
            meter.tick()
            if head not in back:
                back.add(head)
                todo.append(head)
    return back if len(back) == len(seen) else None


def run_completion_dev(query, cap, *, mode):
    """Return (status, ticks) for a validated complete ground Horn Query.

    'off' is the current D path; 'cone' allows the exact same early candidate
    without the SCC gate. 'scc' requires the goal SCC to be closed. Therefore
    SCC cannot discover a candidate missed by 'cone' at the same checkpoint.
    Failure to form a candidate leaves the original FIFO untouched.
    """
    if type(cap) is not int or cap < 0:
        raise ValueError("nonnegative integer work budget required")
    if mode not in ("off", "cone", "scc"):
        raise ValueError("unknown completion mode")
    meter = Meter(cap)
    checkpoint = None
    if mode != "off":
        def checkpoint(q, producers, proven, blocked_on, meter):
            return _closed_wait_cone(q, producers, proven, blocked_on, meter,
                                     scc=mode == "scc")
    try:
        producers, _, _ = make_index(query, meter)
        meter.phase = "search"
        positive, candidate = _suspended(query, producers, meter, False, None,
                                         checkpoint=checkpoint)
    except Stop:
        return "UNKNOWN", meter.used
    status, checked = check_original(query, positive, candidate, cap - meter.used)
    return status, meter.used + checked
