"""In-process #69 comparison of six existing synthetic routes."""
from dataclasses import dataclass, replace

from reproduction.horn_indexed_original_dev import run_horn_original_arm
from reproduction.horn_linked_attempt_dev import (
    GeneratedAttempt, Trial, _parent_query, run_generated_attempt,
)
from reproduction.horn_original_check import check_original

DIRECT = ("whole", "cone", "suspended")
ARMS = DIRECT + ("before", "after", "fail")
DECIDED = ("VERIFIED", "NONDERIVED")
DIRECT_ITEMS = ("index", "slice", "search", "materialize", "check")


@dataclass(frozen=True)
class Slot:
    case_index: int
    layer: tuple[bool, bool]
    arm: str
    cap: int
    state: str = "NOT_STARTED"
    costs: tuple[tuple[str, int], ...] = ()
    cost_complete: bool = False
    stop: str = ""
    adapter_status: str | None = "NOT_STARTED"
    generation: str | None = "NOT_STARTED"
    route: str | None = "NOT_STARTED"
    table_opened: bool | None = False
    score_calls: int | None = 0
    certificate: tuple[int, ...] | frozenset[int] | None = None

    @property
    def spent_known(self):
        return sum(ticks for _, ticks in self.costs)


def compare(cases, cap, *, stop_before=None):
    """Return the 24 predeclared slots even if an in-process route fails."""
    plan = Trial(cases, cap)
    if (stop_before is not None and
            (type(stop_before) is not int or not 0 <= stop_before < 24)):
        raise ValueError("invalid cooperative stop slot")
    slots = [Slot(i, case.layer, arm, cap)
             for i, case in enumerate(plan.cases) for arm in ARMS]
    for i, slot in enumerate(slots):
        if i == stop_before:
            slots[i] = replace(slot, state="INTERRUPTED", cost_complete=True,
                               stop="before launch")
            break
        case = plan.cases[slot.case_index]
        costs = ()
        phase = "generate"
        try:
            if slot.arm not in DIRECT:
                slot = replace(slot, adapter_status=None, generation=None, route=None,
                               table_opened=None, score_calls=None)
                row = run_generated_attempt(case, cap, profile=slot.arm)
                if (type(row) is not GeneratedAttempt or row.case is not case
                        or type(row.cap) is not int or row.cap != cap
                        or type(row.profile) is not str or row.profile != slot.arm):
                    slots[i] = replace(slot, state="EXCEPTION",
                                       stop="generate:unbound receipt")
                    break
                costs = row.costs   # includes its already paid parent_check
                slots[i] = replace(slot, state=row.status, costs=costs,
                                   cost_complete=True, stop=row.stop,
                                   adapter_status=row.adapter_status,
                                   generation=row.generation, route=row.route,
                                   table_opened=row.table_opened,
                                   score_calls=row.score_calls,
                                   certificate=row.certificate)
                continue
            phase = "prepare"
            if cap == 0:
                slots[i] = replace(slot, state="UNKNOWN", cost_complete=True,
                                   stop="prepare")
                continue
            costs = (("prepare", 1),)
            original = _parent_query(case)
            phase = "adapter"
            slot = replace(slot, route=slot.arm, adapter_status=None)
            arm = run_horn_original_arm(original, cap - 1, mode=slot.arm)
            costs += tuple(("arm_" + name, getattr(arm, name)) for name in DIRECT_ITEMS)
            slot = replace(slot, adapter_status=arm.status)
            if arm.status not in DECIDED:
                slots[i] = replace(slot, state="UNKNOWN", costs=costs,
                                   cost_complete=True, stop="adapter:" + arm.stop)
                continue
            phase = "parent_check"
            remainder = cap - sum(ticks for _, ticks in costs)
            status, ticks = check_original(original, arm.status == "VERIFIED",
                                           arm.certificate, remainder)
            costs += (("parent_check", ticks),)
            if status != arm.status:
                slots[i] = replace(slot, state="UNKNOWN", costs=costs, cost_complete=True,
                                   stop="parent_check:" + status)
                continue
            slots[i] = replace(slot, state=status, costs=costs, cost_complete=True,
                               certificate=arm.certificate)
        except (Exception, KeyboardInterrupt) as error:
            state = "INTERRUPTED" if isinstance(error, KeyboardInterrupt) else "EXCEPTION"
            # A missing call return must not be represented as a zero-cost call.
            slots[i] = replace(slot, state=state, costs=costs,
                               stop=phase + ":" + type(error).__name__)
            break
    return tuple(slots)
