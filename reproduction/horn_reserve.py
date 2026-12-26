"""Finite ground Horn development experiment: reserve search work and replay observed fact reads."""
import json

from logistream.core.proof_tasks import Config, generate
from reproduction.horn_alternatives import Alternatives, CASES, RULES
from reproduction.horn_budget_followup import adapt
from reproduction.horn_budget_solver import Meter, Query, Stop, _prepare_index, oracle, suspended
from reproduction.horn_original_check import check_original


class _Reads:
    """Expose only membership, the suspended solver's sole fact operation."""

    def __init__(self, facts, meter):
        self.meter = meter
        self.facts = facts
        self.observed = {}

    def __contains__(self, atom):
        if self.meter is not None:
            self.meter.tick()
        present = atom in self.facts
        self.observed[atom] = present
        return present


class Reserved:
    """One fixed goal and immutable ordered rules; only facts may change."""

    def __init__(self, rules, goal, policy="guard"):
        if policy not in ("heads", "warm", "eager", "guard", "strict", "exact", "trace", "charged"):
            raise ValueError("invalid policy")
        self._rules = tuple((h, tuple(body)) for h, body in rules)
        self._goal = goal
        self._policy = policy
        self._producers = None
        self._proofs = []
        self._entries = []
        self.lookups = 0
        self.last_search_check_ticks = None
        self._full = len(self._rules) + sum(len(b) for _, b in self._rules)

    def _matches(self, key, facts, meter):
        if self._policy == "exact":
            self.lookups += 1
            return key == facts
        for atom, present in key:
            if self._policy == "charged":
                meter.tick()
            self.lookups += 1
            if (atom in facts) != present:
                return False
        return True

    def ask(self, facts, cap):
        if type(cap) is not int or cap < 0:
            raise ValueError("invalid cap")
        self.last_search_check_ticks = None
        q = Query(frozenset(facts), self._rules, self._goal)
        meter = Meter(cap)
        producers = self._producers
        if producers is None:
            try:
                producers, _, _ = _prepare_index(q, meter, build_forward=False)
            except Stop:
                return "UNKNOWN", None, meter.used, False
            if self._policy != "heads":
                self._producers = producers

        # Only cache results of deterministic search, never speculative proofs.
        # Same membership answers imply the same search path and certificate.
        for i, (key, positive, cert) in enumerate(self._entries):
            try:
                matches = self._matches(key, q.facts, meter)
            except Stop:
                return "UNKNOWN", None, meter.used, False
            if matches:
                status, ticks = check_original(q, positive, cert, cap - meter.used)
                if status == "INVALID":
                    raise ValueError("replay mismatch")
                if status == "UNKNOWN":
                    return status, None, meter.used + ticks, False
                self._entries.insert(0, self._entries.pop(i))
                return status, cert, meter.used + ticks, True

        # A failed probe cannot borrow from the reference solver's remaining
        # budget. A truncated probe is inconclusive, never a negative answer.
        bound = {"guard": self._full, "strict": len(self._rules),
                 "eager": cap}.get(self._policy, 0)
        used = meter.used
        for i, proof in enumerate(self._proofs):
            space = min(cap, bound) - used
            if space <= 0:
                break
            status, ticks = check_original(q, True, proof, space)
            used += ticks
            if status == "VERIFIED":
                self._proofs.insert(0, self._proofs.pop(i))
                return status, proof, used, True
            if status == "UNKNOWN":
                break

        search = Meter(cap - used)
        search.phase = "search"
        search_query = q
        if self._policy in ("trace", "charged"):
            reads = _Reads(q.facts, search if self._policy == "charged" else None)
            search_query = Query(reads, self._rules, self._goal)
        try:
            positive, candidate = suspended(search_query, producers, search, False)
        except Stop:
            return "UNKNOWN", None, used + search.used, False
        used += search.used
        cert = tuple(candidate) if positive else frozenset(candidate)
        status, ticks = check_original(q, positive, cert, cap - used)
        used += ticks
        if status == "INVALID":
            raise ValueError("invalid candidate")
        if status == "UNKNOWN":
            return status, None, used, False
        self.last_search_check_ticks = ticks
        if self._policy in ("exact", "trace", "charged"):
            key = q.facts if self._policy == "exact" else tuple(reads.observed.items())
            self._entries.insert(0, (key, positive, cert))
            del self._entries[2:]
        if positive and bound and cert not in self._proofs:
            self._proofs.insert(0, cert)
            del self._proofs[2:]
        return status, cert, used, False


def compare(streams, cap):
    modes = ("cold", "legacy", "heads", "warm", "eager", "guard", "strict", "exact", "trace", "charged")
    stats = {k: dict(decided=0, ticks=0, hits=0, lost_cold=0, lost_warm=0) for k in modes}
    questions = 0
    for rules, goal, stream in streams:
        engines = {k: Reserved(rules, goal, k) for k in modes[2:]}
        engines.update(cold=Alternatives(rules, goal, 0), legacy=Alternatives(rules, goal, 2))
        for facts in stream:
            questions += 1
            q = Query(frozenset(facts), rules, goal)
            expected = "VERIFIED" if oracle(q) else "NONDERIVED"
            decided = {}
            for k in modes:
                status, cert, cost, hit = engines[k].ask(facts, cap)
                if status not in (expected, "UNKNOWN") or cost > cap:
                    raise ValueError("decision or cost mismatch")
                decided[k] = status != "UNKNOWN"
                if decided[k] and check_original(q, expected == "VERIFIED", cert, cap)[0] != status:
                    raise ValueError("invalid evidence")
                row = stats[k]
                row["decided"] += decided[k]
                row["ticks"] += cost
                row["hits"] += hit
            for k in modes:
                for base in ("cold", "warm"):
                    stats[k]["lost_"+base] += decided[base] and not decided[k]
            if decided["warm"] and not (decided["exact"] and decided["trace"]):
                raise ValueError("replay lost a decision")
            if (decided["cold"] and not decided["guard"]) or (decided["heads"] and not decided["strict"]):
                raise ValueError("reservation violated")
        for k in ("exact", "trace", "charged"):
            stats[k].setdefault("lookups", 0)
            stats[k]["lookups"] += engines[k].lookups
    return dict(cap=cap, questions=questions, stats=stats)


def development(restore=True):
    config = Config(depth=6, branch=2, distractors=3, constants=24)
    for i in range(256):
        q = adapt(generate("dev", 9100+i, config))
        # Control stream visits each edited version just once.
        facts = sorted(q.facts)
        stream = [q.facts, q.facts] if restore else [q.facts]
        for atom in facts[:3]:
            stream.append(q.facts - {atom})
            if restore:
                stream.append(q.facts)
        yield q.rules, q.goal, stream


if __name__ == "__main__":
    for name, pattern in CASES.items():
        for cap in (48, 64, 256):
            print(json.dumps(dict(case=name, **compare([(RULES, 8, pattern*(96//len(pattern)))], cap))))
    for name, restore in (("dev", True), ("distinct", False)):
        streams = list(development(restore))
        for cap in (128, 256, 512, 768, 2048):
            print(json.dumps(dict(case=name, **compare(streams, cap))))
