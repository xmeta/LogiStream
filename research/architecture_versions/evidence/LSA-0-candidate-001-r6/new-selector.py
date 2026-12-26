"""Opt-in selector for the existing, finite CELLxGENE recheck experiment.

One instance is confined to one trusted caller's stream label, principal label
and mode. Labels are only scope guards, not authentication or production
authorization; the existing profile has no ACL. There is no receipt import,
shared cache, persistent state, or external evidence ingestion API. An exact
input comparison only selects whether to attempt the native recheck. It never
establishes an answer, validity, authorization, or historic receipt custody.

Budget counts the native adapter's logical search/check ticks only. Python
comparison, dispatch, binding/preparation and physical CPU/RSS/wall costs are
not measured by these counters.
"""
from dataclasses import dataclass

from reproduction import cellxgene_sex_profile_dev as native


def _exact_key(case):
    """Capture only immutable, exactly typed input values; do not compare case.

    No arbitrary equality, hashing, conversion, or display representation.
    The seven fields are the fixed native FieldInput contract. Unsupported or
    incomplete inputs still go through native evaluate, which defines scope.
    """
    if type(case) is not native.FieldInput:
        return None
    key = (case.schema, case.tissue, case.organism, case.presence, case.value,
           case.availability, case.profile_complete)
    return key if _key_shape(key) else None


def _key_shape(key):
    # Guard even internal keys before indexing/comparing arbitrary objects.
    return (type(key) is tuple and len(key) == 7
            and type(key[0]) is str and type(key[1]) is str
            and (key[2] is None or type(key[2]) is str)
            and type(key[3]) is native.Presence
            and (key[4] is None or type(key[4]) is str)
            and type(key[5]) is native.Availability and type(key[6]) is bool)


def _same_key(left, right):
    # Validate each pair before comparing it; exact built-in strings or None
    # only, and enum/bool members by identity. A mismatch never touches later
    # fields, while a match must validate all seven pairs.
    if (type(left) is not tuple or type(right) is not tuple
            or len(left) != 7 or len(right) != 7):
        return False
    return (
        (type(left[0]) is str and type(right[0]) is str and left[0] == right[0])
        and (type(left[1]) is str and type(right[1]) is str and left[1] == right[1])
        and ((left[2] is None or type(left[2]) is str)
             and (right[2] is None or type(right[2]) is str) and left[2] == right[2])
        and (type(left[3]) is native.Presence and type(right[3]) is native.Presence
             and left[3] is right[3])
        and ((left[4] is None or type(left[4]) is str)
             and (right[4] is None or type(right[4]) is str) and left[4] == right[4])
        and (type(left[5]) is native.Availability and type(right[5]) is native.Availability
             and left[5] is right[5])
        and (type(left[6]) is bool and type(right[6]) is bool and left[6] is right[6])
    )


@dataclass(frozen=True)
class Selection:
    decision: native.Decision
    # INITIAL, UNMATCHED, RECHECKED, FALLBACK, or OUTSIDE_STREAM.
    route: str
    recheck_calls: int = 0
    recheck_ticks: int = 0
    full_calls: int = 0
    full_ticks: int = 0
    recheck_reason: str | None = None

    @property
    def used(self):
        """Combined actual logical ticks, not only the final Decision's used."""
        return self.recheck_ticks + self.full_ticks


class RecheckSelector:
    """Serial trusted-caller experiment; not safe for concurrent use/mutation."""

    def __init__(self, *, stream, principal, mode="whole"):
        if (type(stream) is not str or not stream
                or type(principal) is not str or not principal):
            raise ValueError("nonempty exact stream and principal labels required")
        if type(mode) is not str or mode not in native.MODES:
            raise ValueError("unknown mode")
        self._stream, self._principal, self._mode = stream, principal, mode
        self._key = None
        self._receipt = None

    def step(self, case, cap, *, stream, principal):
        """Only this instance's immediately preceding decided result is eligible.

        Scope mismatch abstains without dispatch. Any unsuccessful step loses
        the old state. An exact match still calls native.recheck on the actual
        receipt. A failed check yields only a new native evaluate with the
        remaining cap. The final native Decision (including its own reason and
        operation cost) is returned unchanged, together with total cost/counts.
        """
        previous, receipt = self._key, self._receipt
        # Clear before any failure/exception; never keep earlier state on
        # UNKNOWN. There is no publicly supplied receipt to restore.
        self._key = self._receipt = None
        if type(cap) is not int or cap < 0:
            raise ValueError("nonnegative integer work budget required")
        if (type(stream) is not str or type(principal) is not str
                or stream != self._stream or principal != self._principal):
            return Selection(native.Decision("UNKNOWN", "outside selector stream",
                                             0), "OUTSIDE_STREAM")

        key = _exact_key(case)
        if receipt is not None and _same_key(previous, key):
            checked = native.recheck(case, receipt, cap)
            if checked.status == "UNKNOWN":
                decision = native.evaluate(case, cap - checked.used, mode=self._mode)
                result = Selection(decision, "FALLBACK", recheck_calls=1,
                                   recheck_ticks=checked.used, full_calls=1,
                                   full_ticks=decision.used, recheck_reason=checked.reason)
            else:
                result = Selection(checked, "RECHECKED", recheck_calls=1,
                                   recheck_ticks=checked.used)
        else:
            decision = native.evaluate(case, cap, mode=self._mode)
            result = Selection(decision, "INITIAL" if receipt is None else "UNMATCHED",
                               full_calls=1, full_ticks=decision.used)

        if result.decision.status in ("ALLOW", "DENY") and key is not None:
            self._key = key
            self._receipt = result.decision
        return result
