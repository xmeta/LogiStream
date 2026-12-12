"""Paired synthetic revision study. Run from repository root."""
from collections import Counter
from itertools import permutations, product
import json
import platform
import random
import sys
from time import perf_counter_ns as clock
import tracemalloc

from logistream.experiments.revision_forest import Memory

ORDERS = list(permutations(("fresh", "flush", "retain")))


def stream(seed, length, count, fixed, size=64):
    rng = random.Random(seed)
    draw = lambda: rng.randrange(size)
    half = size // 2

    def local(x):
        return x // half * half + rng.randrange(half)

    initial = [(False, x, x // half * half + (x + 1) % half) for x in range(size)]
    for _ in range(size):
        x = draw()
        initial.append((False, x, local(x)))
    batches = []
    for _ in range(length):
        slot = rng.randrange(2 * size)
        kind = rng.randrange(4)
        x = draw()
        fact = None if not kind else (kind == 1, x, local(x) if kind == 2 else draw())
        queries = [(0 if fixed else draw(), draw()) for _ in range(count)]
        batches.append((slot, fact, queries))
    return initial, batches


def oracle(initial, batches, size=64):
    slots = dict(enumerate(initial, 1))
    # Record -> assertion, rebuilt from current slots at every revision.
    ids = list(slots)
    for i, (slot, fact, queries) in enumerate(batches, len(initial) + 1):
        slots.pop(ids[slot], None)
        ids[slot] = i
        if fact is not None:
            slots[i] = fact
        reach = [0] * size
        deny = set()
        for neg, x, y in slots.values():
            if neg:
                deny.add((x, y))
            else:
                reach[x] |= 1 << y
        for k, row in enumerate(reach):
            mask = 1 << k
            for x, bits in enumerate(reach):
                if bits & mask:
                    reach[x] |= row
        yield slots.copy(), [(bool(reach[x] & (1 << y)), (x, y) in deny)
                             for x, y in queries]


def score(slots, query, answer, expected):
    x, target = query
    for n in answer.path:
        neg, source, x2 = slots[n]
        if neg or source != x:
            raise ValueError("wrong path")
        x = x2
    if answer.path and x != target:
        raise ValueError("wrong endpoint")
    n = answer.objection
    if n is not None and slots[n] != (True, *query):
        raise ValueError("wrong objection")
    if (bool(answer.path), n is not None) != expected:
        raise ValueError("oracle disagreement")


def replay(route, initial, batches, truth=None):
    start = clock()
    memory = Memory(route)
    for slot, fact in enumerate(initial):
        memory.update(slot, fact)
    setup = clock() - start
    times = []
    previous = None
    for j, (slot, fact, queries) in enumerate(batches):
        start = clock()
        memory.update(slot, fact)
        answers = []
        for query in queries:
            answer = memory.ask(*query)
            if not memory.check_evidence(answer, query):
                raise ValueError("invalid evidence")
            answers.append(answer)
        elapsed = clock() - start
        if truth is not None:
            times.append(elapsed)
            slots, labels = truth[j]
            for q, a, label in zip(queries, answers, labels, strict=True):
                score(slots, q, a, label)
            if previous and memory.check_evidence(previous, previous.query):
                raise ValueError("stale acceptance")
            previous = answers[0]
    if truth is None:
        return tracemalloc.get_traced_memory()[1]
    return dict(ns=setup + sum(times), setup_ns=setup,
                p95_ns=sorted(times)[(95 * len(times) - 1) // 100],
                builds=memory.builds, history_bytes=sum(map(len, memory.history)))


def study():
    rows = []
    for length, count, fixed in product((256, 2048), (1, 16), (True, False)):
        for seed, order in enumerate(ORDERS, 101):
            initial, batches = stream(seed, length, count, fixed)
            truth = list(oracle(initial, batches))
            labels = Counter(f"{int(p)}{int(n)}" for _, pairs in truth for p, n in pairs)
            runs = {r: replay(r, initial, batches, truth) for r in order}
            for r in order:
                tracemalloc.start()
                try:
                    runs[r]["peak"] = replay(r, initial, batches)
                finally:
                    tracemalloc.stop()
            rows.append(dict(length=length, count=count, fixed=fixed, seed=seed,
                             labels=labels, runs=runs))
            print(length, count, fixed, seed, flush=True)
    return dict(python=sys.version, platform=platform.platform(), rows=rows)


if __name__ == "__main__":
    result = study()
    with open(sys.argv[1], "x", encoding="utf8") as f:
        json.dump(result, f, indent=2)
        f.write("\n")
