"""Development only. Shrink the search program, never the checking program."""
from collections import Counter, defaultdict
from itertools import groupby
from reproduction.horn_version_scc import Session as Tables


def omissions(rules, *, work=100000, threshold=8, forward=True, adaptive=False, spread=False):
    """Only omit rules entailed by permanently retained rules.

    Bound graph visits, not Python time or memory. At exhaustion retain the
    current and all unprocessed candidates. Original order breaks ties.
    """
    if type(work) is not int or work < 0 or type(threshold) is not int or threshold < 1:
        raise ValueError("invalid compilation limits")
    degree = Counter(h for h, body in rules if len(body) > 1)
    candidates = [i for i, (h, body) in enumerate(rules)
                  if len(body) > 1 and degree[h] >= threshold]
    if not candidates:
        return frozenset()
    # Unary paths to a head suffice for any body containing a path source.
    reverse = defaultdict(list)
    for h, body in rules:
        if len(body) == 1:
            reverse[h].append(body[0])
    omitted = set()
    candidates.sort(key=lambda i: (rules[i][0], len(rules[i][1])))
    last = None
    for i in candidates:
        h, body = rules[i]
        if h != last:
            last = h
            ancestors, stack = {h}, [h]
            while stack:
                for b in reverse.get(stack.pop(), ()):
                    work -= 1
                    if work < 0:
                        return frozenset(omitted)
                    if b not in ancestors:
                        ancestors.add(b)
                        stack.append(b)
        work -= len(body)
        if work < 0:
            return frozenset(omitted)
        if not ancestors.isdisjoint(body):
            omitted.add(i)
    if not forward or len(omitted) == len(candidates):
        return frozenset(omitted)

    consumers = defaultdict(list)
    axioms = set()

    def keep(i):
        head, body = rules[i]
        if not body:
            axioms.add(head)
        for x in body:
            consumers[x].append(i)

    pending = set(candidates)
    for i in range(len(rules)):
        if i not in pending:
            keep(i)
    if spread:
        ordered = []
        for _, group in groupby(candidates, key=lambda i: (rules[i][0], len(rules[i][1]))):
            ids = [i for i in group if i not in omitted]
            n = min(len(ids), 8)
            picks = {j * len(ids) // n for j in range(n)}
            ordered.extend(i for j, i in enumerate(ids) if j in picks)
            ordered.extend(i for j, i in enumerate(ids) if j not in picks)
        candidates = ordered
    probes = removed = 0
    previous_group = None
    for i in candidates:
        if i in omitted:
            continue
        h, body = rules[i]
        group = (h, len(body))
        if group != previous_group:
            previous_group = group
            probes = removed = 0
        # Measure a prefix per conclusion. Skipped rules stay available as
        # witnesses, just like any other permanently retained rule.
        if adaptive and probes == 8 and removed < 2:
            keep(i)
            continue
        probes += 1
        work -= len(axioms) + len(body)
        if work < 0:
            break
        known = axioms.union(body)
        todo, counts = list(known), {}
        while todo and h not in known:
            for j in consumers.get(todo.pop(), ()):
                work -= 1
                if work < 0:
                    return frozenset(omitted)
                head, premises = rules[j]
                if head in known:
                    continue
                counts[j] = counts.get(j, 0) + 1
                if counts[j] == len(premises):
                    known.add(head)
                    todo.append(head)
        if h in known:
            removed += 1
            omitted.add(i)
        else:
            keep(i)
    return frozenset(omitted)


class Session(Tables):
    def __init__(self, rules, inputs, **options):
        self.options = options
        super().__init__(rules, inputs)

    def _omissions(self):
        self.omitted = omissions(self.rules, **self.options)
        return self.omitted


class Shortcuts(Session):
    """Offer omitted rules to the proof writer, not the revision scheduler."""
    def __init__(self, rules, inputs, **options):
        super().__init__(rules, inputs, **options)
        self.shortcuts = defaultdict(list)
        for i in sorted(self.omitted):
            group = self.shortcuts[self.rules[i][0]]
            if len(group) < 8:
                group.append(i)

    def _candidate(self, tables, goal):
        positive, proof = super()._candidate(tables, goal)
        if positive and len(proof) > 1 and goal in self.shortcuts:
            # Original checker charges one tick per ID and inspected premise.
            cost = sum(1 + len(self.rules[i][1]) for i in proof)
            for i in self.shortcuts[goal]:
                body = self.rules[i][1]
                if 1 + len(body) < cost and all(
                        tables[self.index[x]].proof.get(x, -1) is None for x in body):
                    proof, cost = (i,), 1 + len(body)
        return positive, proof
