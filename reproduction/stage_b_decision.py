"""#55 decision from saved Stage B test rows (docs/phase6-stage-b.md section 6). NumPy only.

Primary: full-population checked accuracy difference, CD at (R*, j, w, B)
minus w=0 at (R*, B), paired per (seed, task), mean over included cells.
Two-level bootstrap (10,000 replicates, seed 55): resample the 20 seeds, then
tasks within each cell (shared across seeds; same draw for both routes).
m = 1, two-sided 95% percentile interval. SUPPORTED iff LB > +3 pt, REFUTED
iff UB < +3 pt, else UNRESOLVED; any wrong VERIFIED/NONDERIVED on any row
makes the run invalid (UNRESOLVED). Output: results/stage-b/decision.json.
"""
import gzip
import json
from pathlib import Path

import numpy as np

OUT = Path(__file__).resolve().parents[1] / 'results' / 'stage-b'
SEEDS, N, REPS, THRESHOLD = 20, 500, 10_000, 3.0


def load():
    with gzip.open(OUT / 'test-rows.jsonl.gz', 'rt') as f:
        return [json.loads(line) for line in f]


def matrix(rows, cells, pick):
    out = {c: np.zeros((SEEDS, N), bool) for c in cells}
    seen = set()
    for r in rows:
        if pick(r):
            key = (r['cell'], r['seed'], r['index'])
            if key in seen:
                raise ValueError('duplicate row')
            seen.add(key)
            out[r['cell']][r['seed'], r['index']] = r['status'] == r['expected']
    if len(seen) != len(cells) * SEEDS * N:
        raise ValueError('missing rows')
    return np.stack([out[c] for c in cells]).astype(float)  # cells x seeds x tasks


def interval(diff, positive=None, seed=55):
    """diff: cells x seeds x tasks; positive: optional cells x tasks mask (positive-only mean)."""
    rng = np.random.default_rng(seed)
    C = diff.shape[0]
    stats = np.empty(REPS)
    for b in range(REPS):
        s = rng.integers(SEEDS, size=SEEDS)
        t = rng.integers(N, size=(C, N))
        d = np.take_along_axis(diff[:, s, :], t[:, None, :], 2)
        if positive is None:
            stats[b] = d.mean((1, 2)).mean()
        else:
            p = np.take_along_axis(positive, t, 1)[:, None, :]
            stats[b] = np.mean([(d[c] * p[c]).sum() / max(1, p[c].sum() * SEEDS) for c in range(C)])
    return [float(x) for x in np.percentile(stats, [2.5, 97.5])]


def decide(rows, meta):
    sel = meta['selection']
    cells, Rs = sel['included_cells'], sel['R_star']
    cd = matrix(rows, cells, lambda r: r['route'] == 'cd')
    w0 = matrix(rows, cells, lambda r: r['route'] == 'w0' and r['depth'] == Rs)
    wm = matrix(rows, cells, lambda r: r['route'] == 'w_margin')
    pos = np.zeros((len(cells), N), bool)
    for r in rows:
        if r['route'] == 'slice':
            pos[cells.index(r['cell']), r['index']] = r['expected'] == 'VERIFIED'
    diff = (cd - w0) * 100
    point = float(diff.mean((1, 2)).mean())
    lo, hi = interval(diff)
    wrong = sum(r['status'] not in ('UNKNOWN', r['expected']) for r in rows)
    status = ('UNRESOLVED (invalid: wrong decided outcome)' if wrong else
              'SUPPORTED' if lo > THRESHOLD else 'REFUTED' if hi < THRESHOLD else 'UNRESOLVED')
    per_cell = {}
    for k, c in enumerate(cells):
        base = {name: float(np.mean([r['status'] == r['expected'] for r in rows
                                     if r['cell'] == c and r['route'] == name]))
                for name in ('fifo', 'random', 'overlap', 'slice')}
        by_depth = {str(R): float(np.mean([r['status'] == r['expected'] for r in rows
                                           if r['cell'] == c and r['route'] == 'w0' and r['depth'] == R]))
                    for R in (1, 2, 4, 8, 16)}
        per_cell[c] = {'budget': sel['budget'][c], 'positives': int(pos[k].sum()),
                       'cd_accuracy': float(cd[k].mean()), 'w0_accuracy': float(w0[k].mean()),
                       'w_margin_accuracy': float(wm[k].mean()),
                       'cd_positive_coverage': float(cd[k][:, pos[k]].mean()),
                       'w0_positive_coverage': float(w0[k][:, pos[k]].mean()),
                       'w0_accuracy_by_depth': by_depth, **{f'{n}_accuracy': v for n, v in base.items()}}
    pdiff = float(np.mean([diff[k][:, pos[k]].mean() for k in range(len(cells))]))
    return {'selection': sel, 'status': status, 'threshold_pt': THRESHOLD, 'm': 1,
            'primary_difference_pt': point, 'ci95_pt': [lo, hi],
            'secondary': {'positive_only_difference_pt': pdiff,
                          'positive_only_ci95_pt': interval(diff, pos),
                          'w_margin_minus_w0_pt': float(((wm - w0) * 100).mean((1, 2)).mean()),
                          'w_margin_ci95_pt': interval((wm - w0) * 100)},
            'cells': per_cell, 'wrong_decided_all_rows': wrong,
            'replicates': REPS, 'bootstrap_seed': 55}


if __name__ == '__main__':
    meta = json.loads((OUT / 'test-meta.json').read_text())
    result = decide(load(), meta)
    (OUT / 'decision.json').write_text(json.dumps(result, indent=1, sort_keys=True) + '\n')
    print(json.dumps({k: result[k] for k in ('status', 'primary_difference_pt', 'ci95_pt')}))
