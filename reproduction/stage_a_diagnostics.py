"""Stage A diagnostics for docs/phase6-stage-a.md section 5 (not part of the gate).

* Per cell and route on test: accuracy, positive coverage, errors split into
  positive (VERIFIED expected) and negative, mean firings, scores requested.
* ``label_order``: ordering by the oracle training labels (uses the oracle, a
  diagnostic, never a route) and the union over all archived routes.
* Timing (optional torch): median per-query wall time of model scoring at
  the selected R and of the complete direct evaluator, CPU single thread,
  100 test tasks per cell, warm. Timing is environment dependent and is
  excluded from exact replay.

Output: results/stage-a/diagnostics.json.
"""
import json
import statistics
import time
from pathlib import Path

from logistream.core.demand_core import Index
from logistream.core.guided_search import search
from logistream.core.proof_tasks import generate, least_model
from logistream.experiments.stage_a_baselines import GRID
from reproduction.stage_a_gate import load

OUT = Path(__file__).resolve().parents[1] / 'results' / 'stage-a'
CELLS, BUDGET = 'ABCDEF', dict(zip('ABCDEF', (4, 8, 24, 16, 48, 32)))


def label_scores(task):
    snap = task.snapshot
    model = least_model(snap)
    relevant = set(Index(snap).slice(task.query)[1])
    return [float(i in relevant and h in model and all(a in model for a in b))
            for i, (h, b) in enumerate(snap.rules)]


def routes(rows, selection):
    out, solved = {}, {}
    for r in rows:
        if r['route'] == 'model' and (r['variant'], r['depth']) != (selection['variant'], selection['depth']):
            continue
        name = r['route'] if r['route'] != 'model' else 'model'
        a = out.setdefault((r['cell'], name), dict(n=0, correct=0, pos=0, pos_ok=0, pos_err=0, neg_err=0,
                                                    unknown=0, wrong_decided=0, firings=0, scored=0))
        ok = r['status'] == r['expected']
        a['n'] += 1; a['correct'] += ok; a['firings'] += r['firings']; a['scored'] += r['scored']
        a['unknown'] += r['status'] == 'UNKNOWN'
        a['wrong_decided'] += r['status'] not in ('UNKNOWN', r['expected'])
        if r['expected'] == 'VERIFIED':
            a['pos'] += 1; a['pos_ok'] += ok; a['pos_err'] += not ok
        else:
            a['neg_err'] += not ok
        indices = solved.setdefault(r['cell'], set())
        if ok:
            indices.add(r['index'])
    table = {}
    for (cell, name), a in sorted(out.items()):
        table.setdefault(cell, {})[name] = {
            'rows': a['n'], 'accuracy': a['correct'] / a['n'], 'positive_coverage': a['pos_ok'] / a['pos'],
            'positive_errors': a['pos_err'], 'negative_errors': a['neg_err'], 'unknown': a['unknown'],
            'wrong_decided': a['wrong_decided'], 'mean_firings': a['firings'] / a['n'],
            'mean_scores_requested': a['scored'] / a['n']}
    return table, {c: len(v) / 500 for c, v in sorted(solved.items())}


def union_all(rows):
    """Union over every archived row (all variants, depths, seeds and baselines)."""
    solved = {}
    for r in rows:
        indices = solved.setdefault(r['cell'], set())
        if r['status'] == r['expected']:
            indices.add(r['index'])
    return {c: len(v) / 500 for c, v in sorted(solved.items())}


def label_order():
    out = {}
    for cell, cfg in zip(CELLS, GRID):
        ok = 0
        for i in range(500):
            t = generate('test', i, cfg)
            s = label_scores(t)
            truth = 'VERIFIED' if t.query in least_model(t.snapshot) else 'NONDERIVED'
            ok += search(t.snapshot, t.query, lambda st, ids: [s[k] for k in ids],
                         budget=BUDGET[cell]).status == truth
        out[cell] = ok / 500
    return out


def timing(selection):
    try:
        import torch
    except ImportError:
        return None
    from logistream.experiments import stage_a_model as m
    torch.set_num_threads(1)
    model = m.load(OUT / f"{selection['variant']}-seed0.npz")
    depth, direct, scoring, atoms, rules = selection['depth'], [], [], [], []
    for cfg in GRID:
        for i in range(100):
            t = generate('test', i, cfg)
            m.scores(model, t, (depth,))  # warm
            a = time.perf_counter(); Index(t.snapshot).checked(t.query); direct.append(time.perf_counter() - a)
            a = time.perf_counter(); m.scores(model, t, (depth,)); scoring.append(time.perf_counter() - a)
            x, head, _ = m.features(t)
            atoms.append(len(x)); rules.append(len(head))
    return {'tasks': len(direct), 'direct_median_ms': statistics.median(direct) * 1e3,
            'model_scoring_median_ms': statistics.median(scoring) * 1e3, 'depth': depth,
            'mean_atom_state_bytes': statistics.mean(atoms) * 32 * 4,
            # rule state = the head input [h_head, mean h_body], 2 x 32 floats per rule
            'mean_rule_state_bytes': statistics.mean(rules) * 64 * 4,
            'torch': torch.__version__}


def main():
    selection = json.loads((OUT / 'selection.json').read_text())
    rows = load('test')
    table, union = routes(rows, selection)  # selected config + baselines
    result = {'selection': selection, 'routes': table, 'union_of_routes_accuracy': union,
              'union_all_archived_accuracy': union_all(rows),
              'label_order_accuracy': label_order(), 'environment': {'timing': timing(selection)}}
    (OUT / 'diagnostics.json').write_text(json.dumps(result, indent=1, sort_keys=True) + '\n')
    return result


if __name__ == '__main__':
    r = main()
    print(json.dumps({'label_order': r['label_order_accuracy'], 'union': r['union_of_routes_accuracy'],
                      'timing': r['environment']['timing']}, indent=1))
