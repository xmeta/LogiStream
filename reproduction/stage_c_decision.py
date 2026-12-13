"""#56 decision from saved Stage C test rows (docs/phase6-stage-c.md section 6). NumPy only.

Primary: total logical cost ratio sum(adaptive) / sum(fixed), same model,
same budget, loop cap 16, paired per (seed, task), primary cells G/H/I
pooled. Constraint: checked accuracy difference adaptive minus fixed (all
queries, cell mean). One two-level bootstrap (10,000 replicates, seed 56:
resample the 20 seeds, then tasks within each cell, shared across seeds,
the same draw for both routes and both statistics). SUPPORTED iff ratio
UB < 0.90 and accuracy LB > -1 pt; REFUTED iff ratio LB >= 0.90 or accuracy
UB < -1 pt; else UNRESOLVED. Any wrong VERIFIED/NONDERIVED, a missing
process, a hash mismatch or an incomplete archive makes it UNRESOLVED.
Output: results/stage-c/decision.json.
"""
import gzip
import json
import math
import re
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from logistream.core import adaptive_depth as AD  # noqa: E402

OUT = ROOT / 'results' / 'stage-c'
PRIMARY, SHIFT = ('G', 'H', 'I'), tuple('ABCDEF')
SEEDS, N, START, REPS, TARGET, FLOOR = 20, 500, 500, 10_000, 0.90, -1.0
STAGES = (1, 2, 4, 8, 16)
STATUSES = ('VERIFIED', 'NONDERIVED', 'UNKNOWN')
SHIFT_BUDGETS = dict(zip(SHIFT, (4, 8, 24, 16, 48, 32)))  # = stage_a_model.BUDGET (tested)


def unique_keys(pairs):
    # In particular, repeated process IDs must not silently overwrite a hash.
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError('duplicate JSON key')
    return obj


def load(name):
    data = gzip.decompress((OUT / name).read_bytes())
    return json.loads(data, object_pairs_hook=unique_keys if name == 'test-controls.json.gz' else None)


def validate(rows, cells, budgets):
    seen = set()
    for r in rows:
        if r['cell'] not in cells:
            raise ValueError(f'bad cell {r["cell"]!r}')
        for k, lo, hi in (('seed', 0, SEEDS), ('index', START, START + N), ('a', 1, 10**7), ('n', 1, 10**7)):
            if type(r[k]) is not int or not lo <= r[k] < hi:
                raise ValueError(f'bad {k}: {r[k]!r}')
        key = (r['cell'], r['seed'], r['index'])
        if key in seen:
            raise ValueError(f'duplicate {key}')
        seen.add(key)
        if r['expected'] not in ('VERIFIED', 'NONDERIVED') or len(r['out']) != AD.CAP or len(r['trace']) != AD.CAP - 1:
            raise ValueError(f'bad row {key}')
        for st, f in r['out']:
            if st not in STATUSES or type(f) is not int or not 0 <= f <= budgets[r['cell']]:
                raise ValueError(f'bad outcome in {key}')
    want = {(c, s, i) for c in cells for s in range(SEEDS) for i in range(START, START + N)}
    if seen != want:
        raise ValueError(f'missing {len(want - seen)} / unexpected {len(seen - want)} rows')


def arrays(rows, cells, td, tc):
    """cells x seeds x tasks arrays for fixed and adaptive hits and costs, and stop depths."""
    shape = (len(cells), SEEDS, N)
    z = {k: np.zeros(shape) for k in ('fh', 'ah', 'fc', 'ac', 'r', 'dh', 'dc', 'w')}
    z['hits_by_R'] = np.zeros((AD.CAP,) + shape)
    for row in rows:
        k, s, i = cells.index(row['cell']), row['seed'], row['index'] - START
        e, out, a, n = row['expected'], row['out'], row['a'], row['n']
        r = AD.stop_from_trace([tuple(x) for x in row['trace']], td, tc)
        z['fh'][k, s, i] = out[-1][0] == e
        z['fc'][k, s, i] = AD.cost_fixed(a, n, out[-1][1])
        z['ah'][k, s, i] = out[r - 1][0] == e
        z['ac'][k, s, i] = AD.cost_adaptive(a, n, r, out[r - 1][1])
        z['r'][k, s, i] = r
        z['w'][k, s, i] = sum(st not in ('UNKNOWN', e) for st, _ in out)
        for R in range(AD.CAP):
            z['hits_by_R'][R, k, s, i] = out[R][0] == e
        total, heads = 0, 0
        for R in STAGES:
            st, f = out[R - 1]
            total, heads = total + f, heads + 1
            if st in ('VERIFIED', 'NONDERIVED'):
                break
        z['dh'][k, s, i] = st == e
        z['dc'][k, s, i] = AD.cost_deepening(a, n, R, heads, total)
    return z


def status_of(ratio_ci, acc_ci, wrong):
    """Section 6 rule; any wrong decided outcome invalidates the run."""
    if wrong:
        return 'UNRESOLVED (invalid: wrong decided outcome)'
    if ratio_ci[1] < TARGET and acc_ci[0] > FLOOR:
        return 'SUPPORTED'
    if ratio_ci[0] >= TARGET or acc_ci[1] < FLOOR:
        return 'REFUTED'
    return 'UNRESOLVED'


def validate_weights(meta, runs):
    """Require the complete frozen seed manifest and every (test cell, seed) hash."""
    train = {}
    for run in runs:
        seed, digest = run['seed'], run['weights_sha256']
        if type(seed) is not int or not 0 <= seed < SEEDS or str(seed) in train:
            raise ValueError('bad or repeated training seed')
        if not isinstance(digest, str) or not re.fullmatch('[0-9a-f]{64}', digest):
            raise ValueError('invalid training digest')
        train[str(seed)] = digest
    if len(train) != SEEDS or meta['selection']['weights_sha256'] != train:
        raise ValueError('incomplete or mismatched dev weights')
    expected = {f'{cell}/{seed}': digest for cell in PRIMARY + SHIFT for seed, digest in train.items()}
    if meta['weights_sha256'] != expected:
        raise ValueError('incomplete or mismatched test weights')


def validate_controls(controls, budgets):
    """Controls run once per (cell, task) on seed zero, not once per model seed."""
    labels = {}
    for x in controls:
        cell, index = x['cell'], x['index']
        key = cell, index
        if cell not in PRIMARY + SHIFT or type(index) is not int or not START <= index < START + N:
            raise ValueError(f'bad control ID {key}')
        if key in labels:
            raise ValueError(f'duplicate control {key}')
        status, firings = x['slice']
        ms = x['direct_ms']
        if (x['expected'] not in ('VERIFIED', 'NONDERIVED') or x['direct'] not in STATUSES
                or status not in STATUSES or type(firings) is not int or not 0 <= firings <= budgets[cell]
                or type(ms) not in (int, float) or not math.isfinite(ms) or ms < 0):
            raise ValueError(f'bad control {key}')
        labels[key] = x['expected']
    if labels.keys() != {(c, i) for c in PRIMARY + SHIFT for i in range(START, START + N)}:
        raise ValueError('incomplete control grid')
    return labels


def control_wrong(x):
    """slice may be UNKNOWN (budget); the direct checked evaluator must decide every query."""
    return x['slice'][0] not in ('UNKNOWN', x['expected']) or x['direct'] != x['expected']


def bootstrap(z, seed=56):
    rng = np.random.default_rng(seed)
    C = z['fh'].shape[0]
    ratio, acc = np.empty(REPS), np.empty(REPS)
    for b in range(REPS):
        s = rng.integers(SEEDS, size=SEEDS)
        t = rng.integers(N, size=(C, N))
        pick = lambda x: np.take_along_axis(x[:, s, :], t[:, None, :], 2)  # noqa: E731
        ratio[b] = pick(z['ac']).sum() / pick(z['fc']).sum()
        acc[b] = ((pick(z['ah']) - pick(z['fh'])).mean((1, 2))).mean() * 100
    return ([float(x) for x in np.percentile(ratio, [2.5, 97.5])],
            [float(x) for x in np.percentile(acc, [2.5, 97.5])])


def summary(z, cells, controls):
    out = {}
    for k, c in enumerate(cells):
        ctl = [x for x in controls if x['cell'] == c]
        stops = z['r'][k].ravel()
        prem = (z['r'][k] < AD.CAP) & (z['ah'][k] == 0) & (z['fh'][k] == 1)
        late = (z['r'][k] < AD.CAP) & (z['ah'][k] == 1) & (z['fh'][k] == 0)
        out[c] = {'cost_ratio': float(z['ac'][k].sum() / z['fc'][k].sum()),
                  'fixed_accuracy': float(z['fh'][k].mean()), 'adaptive_accuracy': float(z['ah'][k].mean()),
                  'deepening_accuracy': float(z['dh'][k].mean()),
                  'deepening_cost_ratio': float(z['dc'][k].sum() / z['fc'][k].sum()),
                  'fixed_accuracy_by_R': {str(R): float(z['hits_by_R'][R - 1, k].mean()) for R in (1, 2, 4, 8)},
                  'stop_depth_mean': float(stops.mean()),
                  'stop_depth_histogram': {str(r): int((stops == r).sum()) for r in range(2, AD.CAP + 1)},
                  'premature_stops': int(prem.sum()), 'late_better_stops': int(late.sum()),
                  'slice_accuracy': float(np.mean([x['slice'][0] == x['expected'] for x in ctl])),
                  'direct_accuracy': float(np.mean([x['direct'] == x['expected'] for x in ctl])),
                  'direct_ms_median': float(np.median([x['direct_ms'] for x in ctl])),
                  'wrong_decided': int(z['w'][k].sum())}
    return out


def decide():
    sel = None
    try:
        meta = json.loads((OUT / 'test-meta.json').read_text(), object_pairs_hook=unique_keys)
        sel = meta['selection']
        td, tc = sel['selected']['tau_d'], sel['selected']['tau_c']
        if meta['missing']:
            raise ValueError(f'missing processes {sorted(meta["missing"])}')
        stage_b = ROOT / 'results' / 'stage-b'
        train = json.loads((stage_b / 'train.json').read_text(), object_pairs_hook=unique_keys)
        validate_weights(meta, train['runs'])
        config = json.loads((stage_b / 'selection.json').read_text(), object_pairs_hook=unique_keys)
        budgets = {**config['budget'], **SHIFT_BUDGETS}
        if sel['dev_sha256'] != {c: config['dev_sha256'][c] for c in PRIMARY}:
            raise ValueError('dev hash mismatch')
        if sel != json.loads((OUT / 'selection.json').read_text(), object_pairs_hook=unique_keys):
            raise ValueError('test-meta selection differs from committed selection.json')
        controls = load('test-controls.json.gz')
        labels = validate_controls(controls, budgets)
        rows = load('test-rows.json.gz')
        if any(r['expected'] != labels[(r['cell'], r['index'])] for r in rows):
            raise ValueError('control and model labels disagree')
        validate([r for r in rows if r['cell'] in PRIMARY], PRIMARY, budgets)
        validate([r for r in rows if r['cell'] in SHIFT], SHIFT, budgets)
    except (OSError, EOFError, KeyError, TypeError, ValueError, OverflowError) as e:
        return {'status': f'UNRESOLVED (invalid: {e})', 'selection': sel}
    z = arrays([r for r in rows if r['cell'] in PRIMARY], list(PRIMARY), td, tc)
    zs = arrays([r for r in rows if r['cell'] in SHIFT], list(SHIFT), td, tc)
    ratio = float(z['ac'].sum() / z['fc'].sum())
    acc = float((z['ah'] - z['fh']).mean((1, 2)).mean() * 100)
    ratio_ci, acc_ci = bootstrap(z)
    wrong = int(z['w'].sum() + zs['w'].sum())
    wrong += sum(control_wrong(x) for x in controls)
    status = status_of(ratio_ci, acc_ci, wrong)
    collisions = {c: {k: len(v) for k, v in d.items()} for c, d in meta['leakage'].items()}
    return {'status': status, 'm': 1, 'replicates': REPS, 'bootstrap_seed': 56,
            'thresholds': {'tau_d': td, 'tau_c': tc},
            'primary': {'cost_ratio': ratio, 'cost_ratio_ci95': ratio_ci,
                        'accuracy_difference_pt': acc, 'accuracy_difference_ci95_pt': acc_ci},
            'cells': summary(z, list(PRIMARY), controls),
            'shift': {'cost_ratio': float(zs['ac'].sum() / zs['fc'].sum()),
                      'accuracy_difference_pt': float((zs['ah'] - zs['fh']).mean((1, 2)).mean() * 100),
                      'cells': summary(zs, list(SHIFT), controls)},
            'leakage_collisions': collisions, 'wrong_decided_all': wrong,
            'selection_dev': sel['selected']}


if __name__ == '__main__':
    result = decide()
    (OUT / 'decision.json').write_text(json.dumps(result, indent=1, sort_keys=True) + '\n')
    print(json.dumps({k: result.get(k) for k in ('status', 'primary')}, indent=1))
