"""Development study of rechecked positive proofs for one finite ground Horn goal."""
import json

from reproduction.horn_budget_solver import Query, Meter, Stop, make_index, oracle, suspended
from reproduction.horn_original_check import check_original


class Alternatives:
    """One fixed ordered rule set. Only facts change. Inputs are validated integers."""

    def __init__(self, rules, goal, capacity):
        if type(capacity) is not int or capacity < 0:
            raise ValueError("invalid proof capacity")
        self.rules = tuple((h, tuple(body)) for h, body in rules)
        self.goal = goal
        self.capacity = capacity
        self.proofs = []

    def ask(self, facts, cap):
        if type(cap) is not int or cap < 0:
            raise ValueError("invalid cap")
        q = Query(frozenset(facts), self.rules, self.goal)
        used = 0
        for i, proof in enumerate(self.proofs):
            status, ticks = check_original(q, True, proof, cap-used)
            used += ticks
            if status == "UNKNOWN":
                return status, None, used, False
            if status == "VERIFIED":
                self.proofs.insert(0, self.proofs.pop(i))
                return status, proof, used, True

        meter = Meter(cap-used)
        try:
            producers, _, _ = make_index(q, meter)
            meter.phase = "search"
            positive, candidate = suspended(q, producers, meter, False)
        except Stop:
            return "UNKNOWN", None, used + meter.used, False
        used += meter.used
        cert = tuple(candidate) if positive else frozenset(candidate)
        status, ticks = check_original(q, positive, cert, cap-used)
        used += ticks
        if status == "INVALID":
            raise ValueError("solver produced invalid evidence")
        if status == "UNKNOWN":
            return status, None, used, False
        if positive and self.capacity:
            self.proofs.insert(0, cert)
            del self.proofs[self.capacity:]
        return status, cert, used, False


# Two independent conjunctions plus a cycle without an external seed.
RULES = ((6, (0, 1)), (7, (2, 3)), (8, (6, 4)), (8, (7, 4)), (9, (8,)), (8, (9,)))
A, B = (0, 1, 4), (2, 3, 4)
CASES = {"stable": (A,), "alternate": (A, B),
         "withdraw": (A, B, (0, 2, 4), A, (0, 1, 2, 3), B)}


def trial(pattern, capacity, cap):
    engine = Alternatives(RULES, 8, capacity)
    totals = dict(VERIFIED=0, NONDERIVED=0, UNKNOWN=0, hits=0, ticks=0)
    for i in range(96):
        facts = pattern[i % len(pattern)]
        status, cert, cost, hit = engine.ask(facts, cap)
        q = Query(frozenset(facts), RULES, 8)
        expected = "VERIFIED" if oracle(q) else "NONDERIVED"
        if cost > cap or status not in (expected, "UNKNOWN"):
            raise ValueError("incorrect decision or budget overrun")
        if status != "UNKNOWN" and check_original(q, status == "VERIFIED", cert, cap)[0] != status:
            raise ValueError("evidence mismatch")
        totals[status] += 1
        totals["ticks"] += cost
        totals["hits"] += hit
    return totals


if __name__ == "__main__":
    for name, pattern in CASES.items():
        for cap in (64, 256):
            for capacity in (0, 1, 2):
                print(json.dumps(dict(case=name, cap=cap, capacity=capacity,
                                      **trial(pattern, capacity, cap))))
