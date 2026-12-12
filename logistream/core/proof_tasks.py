"""Synthetic finite ground Horn tasks for Phase 6 Stage A (issue #55).

Each task is an immutable Snapshot plus one query atom. The generator builds a
target AND-OR proof tree and adds distractors: irrelevant forward chains,
cycles, dead-end rules that need an absent premise, and alternative deeper
proofs. Labels come only from ``oracle`` (full saturation by an independent
fixpoint loop), never from the generator's intent, and never enter features.

Splits use disjoint seed ranges; ``fingerprint`` supports leakage checks.
Synthetic data only. This is not a benchmark of general reasoning.
"""
from dataclasses import dataclass
import hashlib
import json
import random

from logistream.core.semantic_core import ARITY, Snapshot

GENERATOR_VERSION = 'horn-tasks-v1'
PREDICATES = tuple(sorted(ARITY))
SPLITS = {'train': 0, 'dev': 1_000_000, 'test': 2_000_000}
SPLIT_SIZE = 1_000_000


@dataclass(frozen=True)
class Config:
    constants: int = 10
    depth: int = 3          # height of the target proof tree
    branch: int = 2         # maximum body size of a target rule
    distractors: int = 2    # distractor rules per target rule (density)
    negative: float = 0.5   # probability of removing a target premise


@dataclass(frozen=True)
class Task:
    split: str
    seed: int
    config: Config
    snapshot: Snapshot
    query: tuple

    @property
    def fingerprint(self):
        return fingerprint(self.snapshot, self.query)


def fingerprint(snap, query):
    data = json.dumps([sorted(snap.facts), sorted(snap.rules), query],
                      separators=(',', ':')).encode()
    return hashlib.sha256(data).hexdigest()


def shape(snap, query):
    """Leakage hash invariant to renaming constants (coarser than isomorphism).

    Each constant becomes 'q0', 'q1' (the query's arguments) or 'x', which is
    all a label-free model can see about constant identity. Equal hashes are a
    conservative superset of renamed copies, so a cross-split collision count
    over-reports leakage rather than missing it.
    """
    def a(atom):
        return (atom[0],) + tuple('q0' if c == query[1] else 'q1' if c == query[2] else 'x'
                                  for c in atom[1:])
    data = json.dumps([sorted(a(f) for f in snap.facts),
                       sorted([a(h), sorted(a(b) for b in body)] for h, body in snap.rules),
                       a(query)], separators=(',', ':')).encode()
    return hashlib.sha256(data).hexdigest()


def least_model(snap):
    """Independent naive fixpoint (shares no code with guided_search)."""
    model = set(snap.facts)
    changed = True
    while changed:
        changed = False
        for head, body in snap.rules:
            if head not in model and all(a in model for a in body):
                model.add(head)
                changed = True
    return frozenset(model)


def oracle(snap, query):
    """True iff query is in the least model."""
    return query in least_model(snap)


def generate(split, index, config=Config()):
    if split not in SPLITS or type(index) is not int or not 0 <= index < SPLIT_SIZE:
        raise ValueError('split or index')
    seed = SPLITS[split] + index
    rng = random.Random(f'{GENERATOR_VERSION}/{seed}/{config}')
    names = [f'c{i}' for i in range(config.constants)]
    pool = [(p, a, b) for p in PREDICATES for a in names for b in names]
    rng.shuffle(pool)
    stream = iter(pool)

    def fresh():
        try:
            return next(stream)
        except StopIteration:
            raise ValueError('atom pool too small for config') from None
    facts, rules, leaves = set(), [], []

    def expand(goal, depth):
        if depth == 0:
            facts.add(goal)
            leaves.append(goal)
            return
        body = tuple(fresh() for _ in range(rng.randint(1, config.branch)))
        rules.append((goal, body))
        for i, a in enumerate(body):
            expand(a, depth - 1 if i == 0 else rng.randint(0, depth - 1))

    query = fresh()
    expand(query, config.depth)
    target, main_leaves = len(rules), list(leaves)
    if rng.random() < 0.5:  # alternative, deeper proof of a target atom
        goal = rng.choice([h for h, _ in rules[:target]])
        expand(goal, config.depth)
    known = sorted(facts | {h for h, _ in rules})
    for _ in range(config.distractors * target):
        kind = rng.random()
        if kind < 0.5:  # forward-applicable chain unrelated to the query
            head = fresh()
            body = tuple(rng.sample(sorted(facts), min(len(facts), rng.randint(1, 2))))
            rules.append((head, body))
            for _ in range(rng.randint(0, config.depth)):
                nxt = fresh()
                rules.append((nxt, (head,)))
                head = nxt
        elif kind < 0.75:  # cycle between two derivable distractor atoms
            a, b = fresh(), fresh()
            rules += [(a, (rng.choice(sorted(facts)),)), (b, (a,)), (a, (b,))]
        else:  # dead end: relevant head, body needs a premise nobody provides
            rules.append((rng.choice(known), (rng.choice(known), fresh())))
    rules = tuple(dict.fromkeys(rules))
    if rng.random() < config.negative:  # drop target premises until underivable
        rng.shuffle(main_leaves)
        for leaf in main_leaves + leaves:
            facts.discard(leaf)
            if not oracle(Snapshot(0, frozenset(facts), rules), query):
                break
    order = list(range(len(rules)))
    rng.shuffle(order)  # rule index carries no generator order
    snap = Snapshot(0, frozenset(facts), tuple(rules[i] for i in order))
    return Task(split, seed, config, snap, query)
