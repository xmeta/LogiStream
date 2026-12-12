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


STATUSES = ('VERIFIED', 'NONDERIVED', 'UNKNOWN')
BASELINES = ('fifo', 'random', 'overlap', 'slice')
DEPTHS = (1, 2, 4, 8, 16)


def _int(v, lo, hi, what):
    if type(v) is not int or not lo <= v < hi:  # rejects bool, float, -1 aliasing
        raise ValueError(f'bad {what}: {v!r}')
    return v


def expected_keys(sel):
    """The exact (cell, route, seed, depth, index) set a complete archive must hold."""
    Rs, keys = sel['R_star'], set()
    for c in sel['included_cells']:
        for i in range(N):
            keys.update((c, b, None, None, i) for b in BASELINES)
            for s in range(SEEDS):
                keys.update((c, 'w0', s, R, i) for R in DEPTHS)
                keys.update(((c, 'cd', s, Rs, i), (c, 'w_margin', s, Rs, i)))
    return keys


def validate(rows, sel, labels=None):
    """Raise ValueError unless rows are exactly one complete, well-typed Stage B archive.

    labels: optional {cell: [expected label by index]} regenerated independently
    from the generator and oracle; without it, labels must at least agree
    across all rows of a task. Returns the per-task expected labels.
    """
    cells, Rs = sel['included_cells'], sel['R_star']
    seen, expected = set(), {}
    for r in rows:
        c = r.get('cell')
        if c not in cells:
            raise ValueError(f'bad cell: {c!r}')
        i = _int(r.get('index'), 0, N, 'index')
        route = r.get('route')
        if route in BASELINES:
            if 'seed' in r or 'depth' in r:
                raise ValueError('baseline row with seed/depth')
            key = (c, route, None, None, i)
        elif route in ('w0', 'cd', 'w_margin'):
            s = _int(r.get('seed'), 0, SEEDS, 'seed')
            R = _int(r.get('depth'), 1, 17, 'depth')
            if (route == 'w0' and R not in DEPTHS) or (route != 'w0' and R != Rs):
                raise ValueError(f'bad depth {R} for {route}')
            key = (c, route, s, R, i)
        else:
            raise ValueError(f'bad route: {route!r}')
        if key in seen:
            raise ValueError(f'duplicate row {key}')
        seen.add(key)
        if r.get('status') not in STATUSES:
            raise ValueError(f'bad status: {r.get("status")!r}')
        _int(r.get('firings'), 0, sel['budget'][c] + 1, 'firings')
        if r.get('expected') not in ('VERIFIED', 'NONDERIVED'):
            raise ValueError(f'bad expected: {r.get("expected")!r}')
        if expected.setdefault((c, i), r['expected']) != r['expected']:
            raise ValueError(f'inconsistent expected label for {(c, i)}')
    want = expected_keys(sel)
    if seen != want:
        raise ValueError(f'missing rows: {len(want - seen)}; unexpected rows: {len(seen - want)}')
    if labels is not None:
        for c in cells:
            if [expected[c, i] for i in range(N)] != list(labels[c]):
                raise ValueError(f'expected labels disagree with the oracle in cell {c}')
    return expected


def matrix(rows, cells, pick):
    """cells x seeds x tasks hit matrix; call only on rows that passed validate."""
    out = {c: np.zeros((SEEDS, N), bool) for c in cells}
    filled = {c: np.zeros((SEEDS, N), bool) for c in cells}
    for r in rows:
        if pick(r):
            out[r['cell']][r['seed'], r['index']] = r['status'] == r['expected']
            filled[r['cell']][r['seed'], r['index']] = True
    if not all(f.all() for f in filled.values()):
        raise ValueError('missing rows')
    return np.stack([out[c] for c in cells]).astype(float)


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


def decide(rows, meta, labels=None):
    sel = meta['selection']
    cells, Rs = sel['included_cells'], sel['R_star']
    try:
        validate(rows, sel, labels)
    except ValueError as e:
        return {'selection': sel, 'status': f'UNRESOLVED (invalid archive: {e})'}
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
    import sys
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    meta = json.loads((OUT / 'test-meta.json').read_text())
    from reproduction.stage_b_audit import oracle  # labels regenerated, never trusted from rows
    result = decide(load(), meta, oracle(meta['selection']['included_cells'])[0])
    (OUT / 'decision.json').write_text(json.dumps(result, indent=1, sort_keys=True) + '\n')
    print(json.dumps({k: result[k] for k in ('status', 'primary_difference_pt', 'ci95_pt')}))
