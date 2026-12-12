"""Stage A exploratory gate (docs/phase6-stage-a.md section 4) from saved test rows.

Comparator per cell = the better of random and overlap on test. PASS iff the
selected model's seed-mean accuracy beats it in >= 5 of 6 cells and the
cell-averaged difference has a two-level bootstrap 95% LB > 0 (10,000
replicates: resample model seeds, then tasks within each cell; the same task
draw is applied to model and comparator). PASS additionally requires zero wrong
VERIFIED/NONDERIVED over all routes, which the manifest requires to be 0.
Output: results/stage-a/gate.json.
"""
import gzip
import json
from pathlib import Path

import numpy as np

OUT = Path(__file__).resolve().parents[1] / 'results' / 'stage-a'
CELLS, SEEDS, N, REPS = 'ABCDEF', 5, 500, 10_000


def load(split='test'):
    with gzip.open(OUT / f'{split}-rows.jsonl.gz', 'rt') as f:
        return [json.loads(line) for line in f]


def gate(rows, selection):
    ok = {}
    for r in rows:
        if r['route'] == 'model' and (r['variant'], r['depth']) != (selection['variant'], selection['depth']):
            continue
        key = (r['route'], r.get('seed'), r['cell'])
        ok.setdefault(key, np.zeros(N, bool))[r['index']] = r['status'] == r['expected']
    cells, model, comp = {}, [], []
    for c in CELLS:
        m = np.stack([ok[('model', s, c)] for s in range(SEEDS)])       # seeds x tasks
        base = {k: ok[(k, None, c)] for k in ('random', 'overlap', 'fifo', 'slice')}
        name = max(('random', 'overlap'), key=lambda k: base[k].mean())
        cells[c] = {'model_seed_mean': m.mean(), 'comparator': name, 'comparator_accuracy': base[name].mean(),
                    'model_per_seed': m.mean(1).tolist(),
                    **{f'{k}_accuracy': v.mean() for k, v in base.items()}}
        cells[c]['beats'] = bool(cells[c]['model_seed_mean'] > cells[c]['comparator_accuracy'])
        model.append(m); comp.append(base[name])
    model, comp = np.stack(model).astype(float), np.stack(comp).astype(float)  # cells x seeds x N, cells x N
    point = float((model.mean(1) - comp).mean())
    rng = np.random.default_rng(55)
    diffs = np.empty(REPS)
    for b in range(REPS):
        s = rng.integers(SEEDS, size=SEEDS)
        t = rng.integers(N, size=(len(CELLS), N))
        m = np.take_along_axis(model[:, s, :], t[:, None, :], 2).mean((1, 2))
        k = np.take_along_axis(comp, t, 1).mean(1)
        diffs[b] = (m - k).mean()
    lo, hi = np.percentile(diffs, [2.5, 97.5])
    wins = sum(v['beats'] for v in cells.values())
    wrong = sum(r['status'] not in ('UNKNOWN', r['expected']) for r in rows)
    return {'selection': selection, 'cells': cells, 'cells_beaten': wins, 'difference': point,
            'ci95': [float(lo), float(hi)], 'replicates': REPS, 'bootstrap_seed': 55,
            'wrong_decided_all_routes': wrong,
            'gate': 'PASS' if wins >= 5 and lo > 0 and wrong == 0 else 'FAIL'}


if __name__ == '__main__':
    sel = json.loads((OUT / 'selection.json').read_text())
    result = gate(load(), sel)
    (OUT / 'gate.json').write_text(json.dumps(result, indent=1, sort_keys=True) + '\n')
    print(json.dumps({k: result[k] for k in ('gate', 'cells_beaten', 'difference', 'ci95')}))
