"""Positive-length reachability for the exact ledger schema only."""
from collections import deque

from logistream.core.ledger import Answer, RULES, _validate_request
from logistream.core.semantic_core import verify


class WitnessSession:
    """One caller-owned positive proof. Every lookup checks the current request."""
    def __init__(self):
        self._last = None
        self._text = None
        self.hits = 0

    def query(self, snap, tip, text):
        if self._last is not None and type(text) is str and text == self._text:
            _validate_request(snap, tip, text, 128, 8, 1)
            if self._last.recheck(snap, tip, text):
                self.hits += 1
                return Answer("VERIFIED", tip, snap.identity, self._last.query,
                              self._last.proof, 0, 1, self._last.depth)
        self._last = None
        self._text = None
        answer = solve_witness(snap, tip, text)
        if answer.status == "VERIFIED":
            self._last = answer
            self._text = text
        return answer


def solve_witness(snap, tip, text, *, fuel=128, max_depth=8, max_checks=1):
    """Find one shortest path backwards. Only a complete traversal rules one out.

    Fuel counts indexing and scanning one directed edge each, separately.
    No intermediate candidate is exposed. The final proof must pass verify.
    """
    query = _validate_request(snap, tip, text, fuel, max_depth, max_checks)
    _, source, target = query
    attempts = checks = depth = 0

    def answer(status, proof=()):
        return Answer(status, tip, snap.identity, query, proof, attempts, checks, depth)

    incoming = {}
    for _, x, y in sorted(snap.facts):
        if attempts >= fuel:
            return answer("UNKNOWN")
        attempts += 1
        incoming.setdefault(y, []).append(x)

    queue = deque([(target, 0)])
    successor = {target: None}
    while queue:
        y, distance = queue.popleft()
        for x in incoming.get(y, ()):
            if attempts >= fuel:
                return answer("UNKNOWN")
            attempts += 1
            # Test the source before suppressing visited nodes. For x == target
            # only a nonempty returning path can justify ancestor(x,x).
            if x != source and x in successor:
                continue
            if distance >= max_depth:
                return answer("UNKNOWN")
            depth = distance + 1
            if x == source:
                if max_checks == 0:
                    return answer("UNKNOWN")
                path = [(source, y)]
                while y != target:
                    path.append((y, successor[y]))
                    y = successor[y]
                proof = _proof(path, target)
                checks = 1
                if not verify(snap, snap.identity, query, proof, 128):
                    return answer("UNKNOWN")
                return answer("VERIFIED", proof)
            successor[x] = y
            queue.append((x, depth))
    return answer("NONDERIVED")


def _proof(path, target):
    """Build a bottom-up derivation with no irrelevant facts or rule nodes."""
    nodes = []
    for x, y in reversed(path):
        fact = ("parent", x, y)
        head = ("ancestor", x, target)
        pos = len(nodes)
        nodes.append((fact, -1, ()))
        if pos == 0:
            body, refs = (fact,), (0,)
        else:
            body, refs = (fact, ("ancestor", y, target)), (pos, pos - 1)
        nodes.append((head, RULES.index((head, body)), refs))
    return tuple(nodes)
