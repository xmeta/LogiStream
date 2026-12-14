"""Opt-in #204 development check of the existing D route, not an evaluator arm."""

from reproduction.horn_budget_solver import Meter, Stop, make_index, suspended
from reproduction.horn_original_check import check_original


def run_suspended_original(query, cap):
    """Return (status, ticks) for a validated, complete ground Horn Query.

    Use the existing D search and pass its raw candidate to the original-rule
    checker with the unspent portion of the same logical work budget. INVALID
    rejects a candidate; it is not a decision about the query.
    """
    if type(cap) is not int or cap < 0:
        raise ValueError("nonnegative integer work budget required")
    meter = Meter(cap)
    try:
        producers, _, _ = make_index(query, meter)
        meter.phase = "search"
        positive, candidate = suspended(query, producers, meter, short_first=False)
    except Stop:
        return "UNKNOWN", meter.used

    status, checked = check_original(query, positive, candidate, cap - meter.used)
    return status, meter.used + checked
