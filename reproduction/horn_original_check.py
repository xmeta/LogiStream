"""Independent evidence check for an already validated finite ground Horn Query.

The caller supplies the complete original integer-atom input, not a slice.
This is neither a grounding validator nor a wall-clock/memory limit.
"""
from logistream.core._horn_original_evidence import _validate_original
from logistream.core.semantic_core import valid
from reproduction.horn_budget_solver import Meter, Stop


def check_original(query, positive, certificate, cap):
    """Return (status, check ticks). INVALID rejects evidence, never a query.

    Charge entry, each proof ID or cut member, each rule head scanned for
    a cut, and every inspected premise. No search state or index is reused.
    """
    return _checked(query, positive, certificate, cap, _validate)


def check_original_symbolic_cut(query, cut, cap):
    """Check a cut over validated original symbolic Horn atoms, not integer IDs."""
    def validate(q, positive, cert, tick):
        return _validate_original(q, positive, cert, tick, negative_atom_valid=valid)
    return _checked(query, False, cut, cap, validate)


def _checked(query, positive, certificate, cap, validate):
    if type(cap) is not int or cap < 0:
        raise ValueError("nonnegative integer check budget required")
    meter = Meter(cap)
    meter.phase = "check"
    try:
        accepted = validate(query, positive, certificate, meter.tick)
    except Stop:
        return "UNKNOWN", meter.used
    if not accepted:
        return "INVALID", meter.used
    return ("VERIFIED" if positive else "NONDERIVED"), meter.used


def _validate(q, positive, cert, tick):
    return _validate_original(q, positive, cert, tick)
