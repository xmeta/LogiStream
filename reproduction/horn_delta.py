"""Fact edits with bounded certificate reuse for one fixed, validated ground Horn query."""
from dataclasses import dataclass
import json
import random

from logistream.core.proof_tasks import Config, generate
from reproduction.horn_budget_followup import adapt
from reproduction.horn_budget_solver import Query, oracle
from reproduction.horn_original_check import check_original
from reproduction.horn_reserve import Reserved, development


@dataclass
class Entry:
    positive: bool
    cert: tuple | frozenset
    dependencies: frozenset
    check_cost: int
    mismatches: int = 0


def compile_entry(q, positive, cert, check_cost, space):
    """Only after successful verification. Charge publication and support extraction."""
    if not space or (positive and check_cost > space):
        return None, 0
    if not positive:
        # A checked cut is itself the set of atoms that must remain absent.
        return Entry(False, cert, cert, check_cost), 1
    # Reproduce the proof order, recording only external premises. A later
    # derivation cannot discharge an earlier reliance on a fact.
    reached, required = set(), set()
    used = 1
    for i in cert:
        head, body = q.rules[i]
        used += 1 + len(body)
        required.update(atom for atom in body if atom not in reached)
        reached.add(head)
    if q.goal not in reached:
        required.add(q.goal)
    if used != check_cost:
        raise ValueError("proof accounting changed")
    return Entry(True, cert, frozenset(required), check_cost), used


MODES = ("warm", "charged", "monotone", "cut", "drop", "repair")


class Session:
    """Apply a tuple of integer fact toggles then ask. Initial facts are shared input."""

    def __init__(self, rules, goal, facts, mode):
        if mode not in MODES:
            raise ValueError("invalid mode")
        self.mode = mode
        self.facts = set(facts)
        self.rules = tuple((head, tuple(body)) for head, body in rules)
        self.goal = goal
        self.solver = Reserved(self.rules, goal, "charged" if mode == "charged" else "warm")
        self.entries = []
        self.maintenance = 0

    def ask(self, edits, cap):
        if type(cap) is not int or cap < len(edits):
            raise ValueError("budget must cover the entire fact update")
        used = len(edits)
        for atom in edits:
            adding = atom not in self.facts
            if adding:
                self.facts.add(atom)
            else:
                self.facts.remove(atom)
            if not self.entries:
                continue
            if self.mode == "monotone":
                # No atom lookups. Only changes in the safe direction survive.
                if self.entries[0].positive != adding:
                    self.entries.clear()
                continue
            for entry in self.entries:
                if not entry.mismatches and adding == entry.positive:
                    continue  # a valid proof survives additions, a cut survives removals
                if used == cap:
                    # Abort cache maintenance, never the rest of the fact edits.
                    self.entries.clear()
                    break
                used += 1
                if atom in entry.dependencies:
                    entry.mismatches += -1 if adding == entry.positive else 1
            if self.mode != "repair":
                self.entries = [e for e in self.entries if not e.mismatches]

        facts = frozenset(self.facts)
        self.maintenance += used - len(edits)
        for entry in self.entries:
            if entry.mismatches:
                continue
            # A still-valid certificate has the same verification cost.
            # If it no longer fits, a fresh search may find a shorter one.
            if entry.check_cost > cap - used:
                continue
            q = Query(facts, self.rules, self.goal)
            status, ticks = check_original(q, entry.positive, entry.cert, cap - used)
            if status in ("INVALID", "UNKNOWN") or ticks != entry.check_cost:
                raise ValueError("dependency or check cost mismatch")
            return status, entry.cert, used + ticks, True

        status, cert, ticks, hit = self.solver.ask(facts, cap - used)
        used += ticks
        if status == "UNKNOWN" or self.mode in ("warm", "charged"):
            return status, cert, used, hit
        positive = status == "VERIFIED"
        check_cost = self.solver.last_search_check_ticks
        if self.mode == "monotone" and used < cap:
            self.entries = [Entry(positive, cert, frozenset(), check_cost)]
            used += 1
            self.maintenance += 1
        elif self.mode in ("drop", "repair") or (self.mode == "cut" and not positive):
            q = Query(facts, self.rules, self.goal)
            entry, cost = compile_entry(q, positive, cert, check_cost, cap - used)
            used += cost
            self.maintenance += cost
            if entry is not None:
                self.entries.insert(0, entry)
                limit = 2 if self.mode == "repair" else 1
                del self.entries[limit:]
        return status, cert, used, hit


def events(streams):
    """Convert snapshots outside the measured solver. A caller must supply edits."""
    for rules, goal, stream in streams:
        previous = stream[0]
        steps = []
        for facts in stream:
            steps.append((tuple(sorted(previous ^ facts)), facts))
            previous = facts
        yield rules, goal, stream[0], steps


def walk():
    """A separate dev range. Toggle rule atoms, including possible new shortcuts."""
    config = Config(depth=6, branch=2, distractors=3, constants=24)
    for i in range(9600, 9856):
        q = adapt(generate("dev", i, config))
        atoms = sorted({a for h, body in q.rules for a in (h, *body)})
        rng = random.Random(i)
        stream = [q.facts]
        for _ in range(7):
            stream.append(stream[-1] ^ {rng.choice(atoms)})
        yield q.rules, q.goal, stream


def compare(cases, cap):
    stats = {k: dict(decided=0, lost=0, gained=0, ticks=0, positive_hits=0,
                     negative_hits=0, maintenance=0) for k in MODES}
    questions = changes = 0
    for rules, goal, initial, steps in cases:
        sessions = {k: Session(rules, goal, initial, k) for k in MODES}
        for edits, facts in steps:
            questions += 1
            changes += len(edits)
            q = Query(facts, rules, goal)
            positive = oracle(q)
            expected = "VERIFIED" if positive else "NONDERIVED"
            decided = {}
            for mode, session in sessions.items():
                status, cert, cost, hit = session.ask(edits, cap)
                if session.facts != facts or cost > cap or status not in (expected, "UNKNOWN"):
                    raise ValueError("state, budget or decision mismatch")
                decided[mode] = status != "UNKNOWN"
                if decided[mode]:
                    if check_original(q, positive, cert, cap)[0] != status:
                        raise ValueError("bad certificate")
                elif cert is not None or hit:
                    raise ValueError("incomplete result was published")
                if mode == "monotone" and decided["warm"] and not decided[mode]:
                    raise ValueError("monotone reuse lost a decision")
                row = stats[mode]
                row["decided"] += decided[mode]
                row["ticks"] += cost
                row["positive_hits" if positive else "negative_hits"] += hit
                row["lost"] += decided["warm"] and not decided[mode]
                row["gained"] += not decided["warm"] and decided[mode]
        for mode, session in sessions.items():
            stats[mode]["maintenance"] += session.maintenance
    # charged counts its trace work inside Reserved, without a separate breakdown.
    stats["charged"]["maintenance"] = None
    return dict(cap=cap, questions=questions, changes=changes, stats=stats)


def datasets():
    yield "restore", list(events(development()))
    yield "distinct", list(events(development(False)))
    yield "walk", list(events(walk()))


if __name__ == "__main__":
    for name, cases in datasets():
        for cap in (128, 256, 512, 2048):
            print(json.dumps(dict(case=name, **compare(cases, cap))))
