"""Synthetic finite ground Horn tasks, generator v2, for the #69 comparison.

docs/neural-crossover-protocol.md fixes the conditions. v1 (``proof_tasks``) makes the target
proof a tree with at most one alternative proof and puts cycles only among distractors, so it
cannot vary the structures #69 asks about. v2 adds, each as its own knob:

- ``relevant``: probability that a distractor event is relevant, its head on the query's
  backward slice (a dead end, directly or through a chain); otherwise it is a forward-applicable
  chain or a cycle unrelated to the query. Chains add several rules per event, so this is not the
  share of distractor *rules*; ``generate_with_stats`` reports that share as measured;
- ``alternatives``: number of extra, deeper proofs of target atoms;
- ``shared``: probability that a non-first body atom of a target rule reuses an atom already
  built by the target proof (a DAG instead of a tree);
- ``cycle``: one two-atom cycle on the target proof itself.

v1 is unchanged; v2 has its own random namespace, so equal indices give unrelated tasks.
Labels come only from ``proof_tasks.oracle``. Synthetic data only.
"""
from dataclasses import dataclass
import random

from logistream.core.proof_tasks import (PREDICATES, SPLITS, SPLIT_SIZE, Task, oracle)
from logistream.core.semantic_core import Snapshot

GENERATOR_VERSION = 'horn-tasks-v2'


@dataclass(frozen=True)
class ConfigV2:
    constants: int = 24
    depth: int = 6           # height of the target proof
    branch: int = 2          # maximum body size of a target rule
    distractors: int = 3     # distractor rules per target rule
    relevant: float = 0.5    # share of distractors relevant to the query
    alternatives: int = 1    # extra deeper proofs of target atoms
    shared: float = 0.0      # probability of reusing a built atom in a target body
    cycle: bool = False      # one two-atom cycle on the target proof
    negative: float = 0.5    # probability of removing target premises

    def __post_init__(self):
        if not (type(self.constants) is int and self.constants >= 2 and type(self.depth) is int
                and self.depth >= 1 and type(self.branch) is int and self.branch >= 1
                and type(self.distractors) is int and self.distractors >= 0
                and type(self.alternatives) is int and self.alternatives >= 0
                and 0 <= self.relevant <= 1 and 0 <= self.shared <= 1 and 0 <= self.negative <= 1
                and type(self.cycle) is bool):
            raise ValueError('config')


def generate(split, index, config=ConfigV2()):
    return generate_with_stats(split, index, config)[0]


def generate_with_stats(split, index, config=ConfigV2()):
    """The task and counts of the rules each part of the generator added (before deduplication):
    ``target``, ``alternative``, ``cycle``, ``relevant`` and ``irrelevant`` distractor rules, and
    ``height``, the height of the target proof as built."""
    if split not in SPLITS or type(index) is not int or not 0 <= index < SPLIT_SIZE:
        raise ValueError('split or index')
    if type(config) is not ConfigV2:
        raise ValueError('config')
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
    built = {}  # finished target atom -> actual height of the proof under it

    def expand(goal, depth, share):
        """Build a proof of ``goal`` of height exactly ``depth`` and return that height."""
        if depth == 0:
            facts.add(goal)
            leaves.append(goal)
            built[goal] = 0
            return 0
        size = rng.randint(1, config.branch)
        body, heights = [], []
        for i in range(size):
            need = depth - 1 if i == 0 else rng.randint(0, depth - 1)
            # Only finished subtrees no taller than needed are reused: sharing adds no cycle and
            # never makes the proof taller than asked.
            reuse = [a for a, h in built.items() if h <= need and a not in body]
            if share and i > 0 and reuse and rng.random() < config.shared:
                atom = rng.choice(sorted(reuse))
                body.append(atom)
                heights.append(built[atom])
                continue
            atom = fresh()
            body.append(atom)
            heights.append(expand(atom, need, share))
        rules.append((goal, tuple(body)))
        built[goal] = 1 + max(heights)
        return built[goal]

    query = fresh()
    height = expand(query, config.depth, True)
    target = len(rules)
    stats = {"target": target, "height": height}
    main_leaves = list(leaves)
    path = [h for h, _ in rules[:target]]
    for _ in range(config.alternatives):  # alternative, deeper proof of a target atom
        expand(rng.choice(path), config.depth, False)
    stats["alternative"] = len(rules) - target
    if config.cycle:  # a <-> x on the target proof; a keeps its own proof
        a = rng.choice(path)
        x = fresh()
        rules += [(x, (a,)), (a, (x,))]
    stats["cycle"] = 2 if config.cycle else 0
    stats["relevant"] = stats["irrelevant"] = 0
    known = sorted({h for h, _ in rules[:target]})
    for _ in range(config.distractors * target):
        before = len(rules)
        relevant = rng.random() < config.relevant
        if relevant:
            head = rng.choice(known)
            if rng.random() < 0.5:  # dead end: relevant head, a premise nobody provides
                rules.append((head, (rng.choice(known), fresh())))
            else:  # relevant chain that bottoms out in a missing premise
                nxt = fresh()
                rules.append((head, (nxt,)))
                for _ in range(rng.randint(0, config.depth - 1)):
                    deeper = fresh()
                    rules.append((nxt, (deeper,)))
                    nxt = deeper
                rules.append((nxt, (fresh(),)))
        elif rng.random() < 0.5:  # forward-applicable chain unrelated to the query
            head = fresh()
            body = tuple(rng.sample(sorted(facts), min(len(facts), rng.randint(1, 2))))
            rules.append((head, body))
            for _ in range(rng.randint(0, config.depth)):
                nxt = fresh()
                rules.append((nxt, (head,)))
                head = nxt
        else:  # cycle between two derivable atoms unrelated to the query
            a, b = fresh(), fresh()
            rules += [(a, (rng.choice(sorted(facts)),)), (b, (a,)), (a, (b,))]
        stats["relevant" if relevant else "irrelevant"] += len(rules) - before
    rules = tuple(dict.fromkeys(rules))
    if rng.random() < config.negative:  # drop target premises until underivable
        rng.shuffle(main_leaves)
        for leaf in main_leaves + leaves:
            facts.discard(leaf)
            if not oracle(Snapshot(0, frozenset(facts), rules), query):
                break
    order = list(range(len(rules)))
    rng.shuffle(order)
    snap = Snapshot(0, frozenset(facts), tuple(rules[i] for i in order))
    return Task(split, seed, config, snap, query), stats
