"""Exact hit-count contrast on decided inputs, independent of kernel costs."""
from collections import Counter

POLICIES = ("lru", "consecutive", "alternate")
INITIAL = (0, 1, 2, 3)


def step(order, pending, x, policy):
    """Model four occupied slots, oldest first. Return state and hit count."""
    if x in order:
        moved = tuple(v for v in order if v != x) + (x,)
        return moved, pending and policy == "alternate", 1
    if policy == "lru" or pending:
        return order[1:] + (x,), False, 0
    return order, True, 0


def contrast(policy, length=8):
    """Group prefixes only if both stacks, flag and cumulative gain agree."""
    states = {(INITIAL, INITIAL, False, 0): (1, ())}
    for _ in range(length):
        following = {}
        for (ref, bank, pending, gain), (count, example) in states.items():
            for x in range(5):
                a, _, before = step(ref, False, x, "lru")
                b, flag, after = step(bank, pending, x, policy)
                key = (a, b, flag, gain + after - before)
                total, witness = following.get(key, (0, example + (x,)))
                following[key] = total + count, witness
        states = following
    counts = Counter()
    examples = {}
    for (_, _, _, gain), (count, example) in states.items():
        counts[gain] += count
        examples.setdefault(gain, example)
    return counts, examples


if __name__ == "__main__":
    for policy in POLICIES[1:]:
        counts, examples = contrast(policy)
        print(policy, sorted(counts.items()))
        for gain in (min(counts), max(counts)):
            print(gain, examples[gain])
