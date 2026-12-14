"""Internal original-rule evidence predicate for validated finite ground Horn inputs."""
from dataclasses import dataclass


@dataclass(frozen=True)
class _GroundInput:
    facts: frozenset
    rules: tuple
    goal: int


def _validate_nonderivation(facts, rules, goal, cut, tick):
    return _validate_original(_GroundInput(facts, rules, goal), False, cut, tick)


def _validate_original(q, positive, cert, tick):
    tick()
    if positive is True:
        if type(cert) not in (list, tuple):
            return False
        reached = set()
        for i in cert:
            tick()
            if type(i) is not int or not 0 <= i < len(q.rules):
                return False
            head, body = q.rules[i]
            for atom in body:
                tick()
                if atom not in q.facts and atom not in reached:
                    return False
            reached.add(head)
        return q.goal in q.facts or q.goal in reached

    if positive is not False or type(cert) not in (set, frozenset):
        return False
    for atom in cert:
        tick()
        if type(atom) is not int or atom in q.facts:
            return False
    if q.goal not in cert:
        return False
    for head, body in q.rules:
        tick()
        if head not in cert:
            continue
        for atom in body:
            tick()
            if atom in cert:
                break
        else:
            return False  # Includes an empty body: no premise blocks it.
    return True
