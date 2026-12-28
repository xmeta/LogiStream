"""Development-only, stream-local routing for the fixed finite Horn profile."""
from dataclasses import replace

from reproduction import cellxgene_sex_profile_dev as profile


def _key(case):
    # Do not dispatch equality/hash to unvalidated user objects (including
    # bool-like integers). The profile still checks scope and canonical binding.
    if (type(case) is not profile.FieldInput or type(case.schema) is not str
            or type(case.tissue) is not str or type(case.presence) is not profile.Presence
            or type(case.availability) is not profile.Availability
            or type(case.profile_complete) is not bool
            or (case.organism is not None and type(case.organism) is not str)
            or (case.value is not None and type(case.value) is not str)):
        return None
    return (case.schema, case.tissue, case.organism, case.presence, case.value,
            case.availability, case.profile_complete)


class Admission:
    """One trusted stream, fixed mode. Keys may only nominate evidence."""
    def __init__(self, mode, slots):
        if type(mode) is not str or mode not in profile.MODES:
            raise ValueError("mode")
        if type(slots) is not int or slots not in (1, 4):
            raise ValueError("slots")
        self.mode = mode
        self.slots = slots
        self._entries = {}
        self.attempts = self.fallbacks = 0

    def request(self, case, cap):
        if type(cap) is not int or cap < 0:
            raise ValueError("cap")
        key = _key(case)
        receipt = self._entries.pop(key, None)
        spent = 0
        if receipt is not None:
            self.attempts += 1
            checked = profile.recheck(case, receipt, cap)
            if checked.status != "UNKNOWN":
                self._entries[key] = checked
                return checked
            self.fallbacks += 1
            spent = checked.used
        result = profile.evaluate(case, cap - spent, mode=self.mode)
        if spent:
            result = replace(result, used=spent + result.used)
        if key is not None and result.status != "UNKNOWN":
            if len(self._entries) == self.slots:
                del self._entries[next(iter(self._entries))]
            self._entries[key] = result
        return result
