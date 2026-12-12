"""Fixed eight-person parent graph pilot. Model scores rank rules only."""
import random
from dataclasses import replace

from logistream.core.ledger import DOMAIN, GENESIS, RULES, Record, encode, transition
from logistream.core.semantic_core import Snapshot


def scenario(seed):
    rng = random.Random(seed)
    order = list(DOMAIN)
    rng.shuffle(order)
    n = (1, 3, 5, 7)[seed % 4]
    events = []
    for i in range(n):
        a, b = order[i:i+2]
        row = Record(f"parent({a},{b})", "generated", len(events))
        events.extend([row, replace(row, status="ADMIT", ref=len(events)+1, source="operator")])
    for _ in range(seed % 5):
        a, b = rng.sample(order, 2)
        events.append(Record(f"parent({a},{b})", "noise", len(events), "HYPOTHESIS"))
    if seed % 3 == 0:
        events.append(replace(events[2*(n//2)+1], status="RETRACT", acquired=len(events)))
    return events, f"ancestor({order[0]},{order[n]})"


def reconstruct(records):
    history, active, tip = [], {}, GENESIS
    for event in records:
        transition(history, active, event)
        _, tip = encode(tip, event)
    return Snapshot(len(history), frozenset(active.values()), RULES), tip


def reachable(snap, query):
    frontier = [query[1]]
    visited = set()
    while frontier:
        a = frontier.pop()
        if a in visited:
            continue
        visited.add(a)
        for _, x, y in snap.facts:
            if x == a:
                if y == query[2]:
                    return True
                frontier.append(y)
    return False


def neural_rank(model, snap, query):
    import torch
    # Use the same trained model in both directions. One query per rule
    # source, scores never become premises.
    arcs = sorted((DOMAIN.index(x), DOMAIN.index(y)) for _, x, y in snap.facts)
    keys = [x for x, y in arcs] + [8 + y for x, y in arcs]
    vals = [y for x, y in arcs] + [x for x, y in arcs]
    ids = torch.tensor([keys + [x] for x in range(16)])
    values = torch.tensor([vals + [8]] * 16)
    with torch.no_grad():
        scores = model(ids, values)
        if not scores.isfinite().all():
            raise ArithmeticError("invalid guidance")
        scores = scores.tolist()

    def rank(rule):
        head, body = rule
        _, a, b = body[0]
        i, j = DOMAIN.index(a), DOMAIN.index(b)
        return head[2] != query[2], -(scores[i][j] + scores[8+j][i])
    return rank


def replay_delta(model, original, revised, period):
    """Reuse only identical prefix state. Position zero is always available."""
    import torch
    import torch.nn.functional as F
    if model.kind != "role" or model.lm or period < 1:
        raise ValueError("only the input-local role recurrence is supported")

    def advance(state, pair):
        i, j = pair
        x = model.token.weight[i]
        h = x + model.role.weight[0] + model.value.weight[j]
        key = F.normalize(model.key(x), dim=0)
        error = model.payload(h) - state @ key
        return state + model.beta(h).sigmoid() * torch.outer(error, key)

    common = 0
    for old, new in zip(original, revised):
        if old != new:
            break
        common += 1
    with torch.no_grad():
        state = torch.zeros(16, 16)
        saved = {0: state}
        for i, pair in enumerate(original, 1):
            state = advance(state, pair)
            if i % period == 0:
                saved[i] = state
        start = max(i for i in saved if i <= common)
        state = saved[start]
        for pair in revised[start:]:
            state = advance(state, pair)
        return state, start, len(saved) * state.numel() * state.element_size()
