"""Phase 6 Stage A (#55): non-learned ordering baselines on the dev split only.

Measures how many rule firings each candidate order needs and its checked
accuracy at fixed per-query firing budgets. The sealed test split is not
generated here. Orders:

* fifo      arrival order, then lowest legal ID (no scores)
* random    seeded uniform scores per query
* overlap   simple heuristic: constants shared with the query, plus 0.5 if the
            head predicate matches; uses no labels
* slice     exact symbolic relevance from demand_core's backward slice; its
            slice visits are counted separately. Reference, not a learned route
* direct    demand_core Index.checked (exact checked evaluator), for cost only

Labels come from proof_tasks.oracle. Deterministic; CPU only; JSON on stdout.
"""
import hashlib
import json
import random
import statistics

from logistream.core.demand_core import Index
from logistream.core.guided_search import search
from logistream.core.proof_tasks import Config, GENERATOR_VERSION, generate, oracle

GRID = (Config(depth=2), Config(depth=3), Config(depth=4, constants=14),
        Config(depth=3, distractors=4, constants=14), Config(depth=5, constants=18),
        Config(depth=4, distractors=4, constants=18))
TASKS = 200
BUDGETS = (4, 8, 12, 16, 24, 32, 48, 64, 96)
UNBOUNDED = 10**9


def overlap(state, ids):
    q = state.query
    return [len(set(h[1:]) & set(q[1:])) + 0.5 * (h[0] == q[0])
            for h in (state.snapshot.rules[i][0] for i in ids)]


def orders(task):
    rng = random.Random(f'stage-a-random/{task.seed}/{task.config}')
    relevant = set(Index(task.snapshot).slice(task.query)[1])
    return {'fifo': None,
            'random': lambda s, ids: [rng.random() for _ in ids],
            'overlap': overlap,
            'slice': lambda s, ids: [float(i in relevant) for i in ids]}


def cell(config):
    tasks = [generate('dev', i, config) for i in range(TASKS)]
    labels = [oracle(t.snapshot, t.query) for t in tasks]
    digest = hashlib.sha256(''.join(t.fingerprint for t in tasks).encode()).hexdigest()
    out = {'config': vars(config), 'tasks': TASKS, 'positives': sum(labels), 'dev_sha256': digest,
           'mean_rules': statistics.mean(len(t.snapshot.rules) for t in tasks), 'orders': {}}
    need = {}
    for name in ('fifo', 'random', 'overlap', 'slice'):
        firings = []
        for t, label in zip(tasks, labels):
            r = search(t.snapshot, t.query, orders(t)[name], budget=UNBOUNDED)
            if r.status != ('VERIFIED' if label else 'NONDERIVED'):
                raise AssertionError('unbounded search disagrees with oracle')
            firings.append(r.firings)
        need[name] = firings
        pos = [f for f, y in zip(firings, labels) if y]
        acc = {}
        for b in BUDGETS:
            # Outcome at budget b equals the unbounded outcome iff it needed <= b firings.
            ok = [f <= b for f in firings]
            acc[str(b)] = {'accuracy': sum(ok) / TASKS,
                           'positive_coverage': sum(o for o, y in zip(ok, labels) if y) / max(1, sum(labels))}
        out['orders'][name] = {'positive_firings_median': statistics.median(pos),
                               'positive_firings_mean': statistics.mean(pos),
                               'negative_firings_mean': statistics.mean(f for f, y in zip(firings, labels) if not y),
                               'at_budget': acc}
    overlap_acc = out['orders']['overlap']['at_budget']
    # Frozen rule (docs/phase6-stage-a.md section 2): smallest budget at which
    # the overlap heuristic's dev accuracy is in [0.5, 0.95].
    out['budget'] = next(b for b in BUDGETS if 0.5 <= overlap_acc[str(b)]['accuracy'] <= 0.95)
    direct = [Index(t.snapshot).checked(t.query)[2] for t in tasks]
    out['direct'] = {k: statistics.mean(m[k] for m in direct)
                     for k in ('slice_body_visits', 'forward_body_visits', 'fired')}
    return out


def main():
    print(json.dumps({'generator': GENERATOR_VERSION, 'split': 'dev',
                      'cells': [cell(c) for c in GRID]}, indent=1, sort_keys=True))


if __name__ == '__main__':
    main()
