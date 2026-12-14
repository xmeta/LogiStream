"""#209 development evidence for one declared fact-withdrawal candidate.

This evaluates an isolated finite definite-Horn world. EVIDENCE_MATCH is
relative to the declared target and protected conclusions; it is neither a
publication decision, a minimal repair proof, nor a cause attribution.
"""
from dataclasses import dataclass
from hashlib import sha256
import json

from reproduction.horn_budget_solver import Query
from reproduction.horn_suspension_original_dev import run_suspended_original


def _atom(value):
    return type(value) is int and value >= 0


@dataclass(frozen=True)
class World:
    version: str
    facts: frozenset
    rules: tuple
    target: int
    protected: tuple

    def __post_init__(self):
        if (type(self.version) is not str or not self.version
                or type(self.facts) is not frozenset or not all(map(_atom, self.facts))
                or type(self.rules) is not tuple or not _atom(self.target)
                or type(self.protected) is not tuple or not self.protected
                or not all(map(_atom, self.protected))
                or len(set(self.protected)) != len(self.protected)
                or self.target in self.protected):
            raise ValueError("invalid declared world")
        for rule in self.rules:
            if (type(rule) is not tuple or len(rule) != 2 or not _atom(rule[0])
                    or type(rule[1]) is not tuple or not all(map(_atom, rule[1]))):
                raise ValueError("invalid complete ground Horn rule")

    def identity(self):
        raw = json.dumps(["repair-world-v1", self.version, sorted(self.facts), self.rules,
                          self.target, self.protected], separators=(",", ":")).encode()
        return sha256(raw).hexdigest()


@dataclass(frozen=True)
class Withdrawal:
    world_sha256: str
    facts: frozenset


@dataclass(frozen=True)
class Assessment:
    world_sha256: str
    removed: tuple
    status: str
    checks: tuple  # (phase, goal, original-check status, index/search/check ticks)
    ticks: int


def assess(world, candidate, cap):
    """Bind the candidate before search, then check the full original rule list.

    One cap covers all original-backed solver checks, in fixed order. World
    construction, input validation, identity and delta materialization are
    outside this logical tick unit; no actual resource accounting is implied.
    """
    if type(cap) is not int or cap < 0:
        raise ValueError("nonnegative integer solver/check cap required")
    if type(world) is not World or type(candidate) is not Withdrawal:
        raise ValueError("declared World and Withdrawal required")
    identity = world.identity()
    if (type(candidate.world_sha256) is not str or candidate.world_sha256 != identity
            or type(candidate.facts) is not frozenset
            or not candidate.facts or not all(map(_atom, candidate.facts))
            or not candidate.facts <= world.facts):
        return Assessment(identity, (), "INVALID", (), 0)

    removed = tuple(sorted(candidate.facts))
    after = world.facts - candidate.facts
    checks = []
    used = 0

    def report(status):
        return Assessment(identity, removed, status, tuple(checks), used)

    for phase, facts in (("original", world.facts), ("delta", after)):
        for goal in (world.target, *world.protected):
            query = Query(facts, world.rules, goal)
            status, work = run_suspended_original(query, cap - used)
            used += work
            checks.append((phase, goal, status, work))
            if status in ("INVALID", "UNKNOWN"):
                return report(status)
            if phase == "original" and status != "VERIFIED":
                return report("INVALID")  # Declared original goal not established.
    revised = tuple(check[2] for check in checks[-(1 + len(world.protected)):])
    required = ("NONDERIVED",) + ("VERIFIED",) * len(world.protected)
    return report("EVIDENCE_MATCH" if revised == required else "REJECTED")
