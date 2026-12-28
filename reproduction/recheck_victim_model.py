"""Exact worst-case misses after a switch to at most four active keys."""
from itertools import product
from math import inf

POLICIES = ("lru", "consecutive", "alternate", "second_newest", "newest")


def move(flag, rank, policy):
    """Oldest first. Rank 4 is a miss. Return the removed position and next bit."""
    if policy not in POLICIES:
        raise ValueError("unknown policy")
    if rank < 4:
        return rank, (flag if policy == "alternate" else
                      policy in ("second_newest", "newest") and rank == 0)
    if policy in ("consecutive", "alternate"):
        return (0, False) if flag else (None, True)
    if policy == "lru":
        return 0, False
    if not flag:
        return 0, True
    return (2 if policy == "second_newest" else 3), False


def graph(policy, active):
    """Quotient by key renaming. One means a resident belongs to the new set."""
    if active not in range(1, 5):
        raise ValueError("active width")
    edges = {}
    for order in product((0, 1), repeat=4):
        if sum(order) > active:
            continue
        for bit in (False, True):
            state = order, bit
            edges[state] = []
            for rank, possible in enumerate((*order, sum(order) < active)):
                if possible:
                    victim, flag = move(bit, rank, policy)
                    after = order if victim is None else order[:victim] + order[victim+1:] + (1,)
                    edges[state].append((int(rank == 4), (after, flag)))
    return edges


def potential(policy, active):
    """Least upper bound per state. A positive-weight cycle has no finite bound."""
    edges = graph(policy, active)
    values = dict.fromkeys(edges, 0)
    for _ in range(len(edges)):
        updated = {s: max(cost + values[t] for cost, t in choices)
                   for s, choices in edges.items()}
        if updated == values:
            return values
        values = updated
    return None


def bounds(policy):
    result = []
    for active in range(1, 5):
        values = potential(policy, active)
        result.append(inf if values is None else max(values.values()))
    return result


if __name__ == "__main__":
    for name in POLICIES:
        print(name, bounds(name))
