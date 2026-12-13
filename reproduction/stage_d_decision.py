"""#56 Stage D decision from saved test rows (docs/phase6-stage-d.md section 6). NumPy only.

For each tested route X in {DR, DC} at its committed schedule: accuracy
difference X minus fixed (all queries, cell mean over G/H/I) and cost ratio
sum X / sum fixed, paired per (seed, task). One two-level bootstrap
(10,000 replicates, seed 57; seeds, then tasks within each cell shared
across seeds; the same draw for all statistics), 97.5% percentile intervals
(m = 2). Per route: SUPPORTED iff accuracy LB > +1 pt and cost UB < 1.0;
REFUTED iff accuracy UB <= +1 pt or cost LB >= 1.0; else UNRESOLVED.
H-DEEPEN: SUPPORTED iff any route SUPPORTED, REFUTED iff every route
REFUTED (dev-only refutations count), else UNRESOLVED. Any wrong decided
outcome, missing process, hash or selection mismatch, or incomplete archive
makes it UNRESOLVED (invalid).

    python -m reproduction.stage_d_decision          # print the decision
    python -m reproduction.stage_d_decision --write  # write results/stage-d/decision.json once
"""
import gzip
import itertools
import json
import math
import re
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from logistream.core import adaptive_depth as AD  # noqa: E402

OUT = ROOT / 'results' / 'stage-d'
PRIMARY = ('G', 'H', 'I')
ROUTES = ('DR', 'DC')
SEEDS, N, START, REPS, GAIN, COST = 20, 500, 1000, 10_000, 1.0, 1.0
LEVEL = (1.25, 98.75)  # 97.5% two-sided, Bonferroni m = 2
STATUSES = ('VERIFIED', 'NONDERIVED', 'UNKNOWN')
DEPTHS = (1, 2, 4, 8, 16)
SCHEDULES = tuple('-'.join(map(str, s)) for m in range(2, 6) for s in itertools.combinations(DEPTHS, m))


def unique_keys(pairs):
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError('duplicate JSON key')
    return obj


def load(name):
    return json.loads(gzip.decompress((OUT / name).read_bytes()), object_pairs_hook=unique_keys)


def expected_weights(runs):
    """Complete frozen seed manifest; every (cell, seed) job hashed to it, in dev and test."""
    train = {}
    for run in runs:
        seed, digest = run['seed'], run['weights_sha256']
        if type(seed) is not int or not 0 <= seed < SEEDS or str(seed) in train:
            raise ValueError('bad or repeated training seed')
        if not isinstance(digest, str) or not re.fullmatch('[0-9a-f]{64}', digest):
            raise ValueError('invalid training digest')
        train[str(seed)] = digest
    expected = {f'{c}/{s}': d for c in PRIMARY for s, d in train.items()}
    if len(train) != SEEDS:
        raise ValueError('incomplete training manifest')
    return expected


def validate_weights(meta, runs):
    expected = expected_weights(runs)
    if meta['weights_sha256'] != expected:
        raise ValueError('incomplete or mismatched test weights')
    if meta['selection']['weights_sha256'] != expected:
        raise ValueError('incomplete or mismatched dev weights')


def validate_controls(controls, budgets):
    """Controls run once per (cell, task) on seed 0; returns their labels."""
    labels = {}
    for x in controls:
        key = x['cell'], x['index']
        if key[0] not in PRIMARY or type(key[1]) is not int or not START <= key[1] < START + N:
            raise ValueError(f'bad control ID {key}')
        if key in labels:
            raise ValueError(f'duplicate control {key}')
        st, f = x['slice']
        ms = x['direct_ms']
        if (x['expected'] not in ('VERIFIED', 'NONDERIVED') or x['direct'] not in STATUSES
                or st not in STATUSES or type(f) is not int or not 0 <= f <= budgets[key[0]]
                or type(ms) not in (int, float) or not math.isfinite(ms) or ms < 0):
            raise ValueError(f'bad control {key}')
        labels[key] = x['expected']
    if labels.keys() != {(c, i) for c in PRIMARY for i in range(START, START + N)}:
        raise ValueError('incomplete control grid')
    return labels


def route_status(acc_ci, cost_ci):
    if acc_ci[0] > GAIN and cost_ci[1] < COST:
        return 'SUPPORTED'
    if acc_ci[1] <= GAIN or cost_ci[0] >= COST:
        return 'REFUTED'
    return 'UNRESOLVED'


def overall(statuses, wrong=0):
    """statuses: route -> status (tested) or 'REFUTED (dev only): ...'."""
    if wrong:
        return 'UNRESOLVED (invalid: wrong decided outcome)'
    vals = list(statuses.values())
    if any(v == 'SUPPORTED' for v in vals):
        return 'SUPPORTED'
    if vals and all(v.startswith('REFUTED') for v in vals):
        return 'REFUTED'
    return 'UNRESOLVED'


def control_wrong(x):
    return x['slice'][0] not in ('UNKNOWN', x['expected']) or x['direct'] != x['expected']


def _out(o, budget, extra, sched=DEPTHS):
    """[status, firings] or, with extra, [status, firings, deepest, stages]; deepest = sched[stages - 1]."""
    ok = type(o) is list and len(o) == 2 + extra and o[0] in STATUSES
    ok = ok and all(type(v) is int for v in o[1:]) and 0 <= o[1] <= budget
    if ok and extra:
        ok = 1 <= o[3] <= len(sched) and o[2] == sched[o[3] - 1]
    return ok


def schedule(key):
    return tuple(int(x) for x in key.split('-'))


def validate(rows, budgets, schedules):
    seen = set()
    for r in rows:
        if r.get('cell') not in PRIMARY:
            raise ValueError(f'bad cell {r.get("cell")!r}')
        for k, lo, hi in (('seed', 0, SEEDS), ('index', START, START + N), ('a', 1, 10**7), ('n', 1, 10**7)):
            if type(r[k]) is not int or not lo <= r[k] < hi:
                raise ValueError(f'bad {k}: {r[k]!r}')
        key = (r['cell'], r['seed'], r['index'])
        if key in seen:
            raise ValueError(f'duplicate {key}')
        seen.add(key)
        b = budgets[r['cell']]
        if r['expected'] not in ('VERIFIED', 'NONDERIVED') or not _out(r['fixed'], b, 0):
            raise ValueError(f'bad row {key}')
        for route in ROUTES:
            if type(r[route]) is not dict or set(r[route]) != set(schedules):
                raise ValueError(f'bad {route} schedule set in {key}')
            for s in schedules:
                if not _out(r[route][s], b, 2, schedule(s)):
                    raise ValueError(f'bad {route} {s} in {key}')
        if not _out(r['fixed_5B'], 5 * b, 0) or not _out(r['deepening_full'], 5 * b, 2):
            raise ValueError(f'bad secondary in {key}')
        if type(r['fixed_R']) is not dict or set(r['fixed_R']) != {'1', '2', '4', '8'} or not all(
                _out(o, b, 0) for o in r['fixed_R'].values()):
            raise ValueError(f'bad fixed_R in {key}')
    want = {(c, s, i) for c in PRIMARY for s in range(SEEDS) for i in range(START, START + N)}
    if seen != want:
        raise ValueError(f'missing {len(want - seen)} / unexpected {len(seen - want)} rows')


def wrong_count(row, schedules):
    e = row['expected']
    outs = [row['fixed'], row['fixed_5B'], row['deepening_full'], *row['fixed_R'].values()]
    outs += [row[r][s] for r in ROUTES for s in schedules]
    return sum(o[0] not in ('UNKNOWN', e) for o in outs)


def arrays(rows, picks):
    shape = (len(PRIMARY), SEEDS, N)
    z = {k: np.zeros(shape) for k in ('fh', 'fc', 'f5h', 'f5c', 'df_h', 'df_c', 'pos')}
    for R in ('1', '2', '4', '8'):
        z['fR' + R] = np.zeros(shape)
    for r in picks:
        for x in ('h', 'c', 'reach', 'success'):
            z[r + x] = np.zeros(shape)
    for row in rows:
        k, s, i = PRIMARY.index(row['cell']), row['seed'], row['index'] - START
        e, a, n = row['expected'], row['a'], row['n']
        z['pos'][k, s, i] = e == 'VERIFIED'
        for R, o in row['fixed_R'].items():
            z['fR' + R][k, s, i] = o[0] == e
        z['fh'][k, s, i] = row['fixed'][0] == e
        z['fc'][k, s, i] = AD.cost_fixed(a, n, row['fixed'][1])
        z['f5h'][k, s, i] = row['fixed_5B'][0] == e
        z['f5c'][k, s, i] = AD.cost_fixed(a, n, row['fixed_5B'][1])
        d = row['deepening_full']
        z['df_h'][k, s, i] = d[0] == e
        z['df_c'][k, s, i] = AD.cost_deepening(a, n, d[2], d[3], d[1])
        for r, sched in picks.items():
            o = row[r][sched]
            z[r + 'h'][k, s, i] = o[0] == e
            z[r + 'c'][k, s, i] = AD.cost_deepening(a, n, o[2], o[3], o[1])
            z[r + 'reach'][k, s, i] = o[3]
            z[r + 'success'][k, s, i] = o[3] if o[0] == e else 0
    return z


def read_json(path):
    return json.loads(path.read_text(), object_pairs_hook=unique_keys)


def gain_pt(hits, fixed):
    # Both the full grid and each resample have equal counts per cell.
    return 100 * (int(hits.sum(dtype=np.int64)) - int(fixed.sum(dtype=np.int64))) / hits.size


def validate_selection(sel, stage_b, runs):
    no_schedule = 'REFUTED (dev only): no schedule with dev cost ratio < 1.0'
    low_gain = 'REFUTED (dev only): selected dev accuracy gain <= +1 pt'
    if set(sel['routes']) != set(ROUTES):
        raise ValueError('incomplete route set')
    picks = {}
    for r, v in sel['routes'].items():
        mode = v['status']
        if mode == no_schedule:
            if v['selected'] is not None:
                raise ValueError('unexpected selected schedule')
            continue
        if mode not in ('TEST', low_gain):
            raise ValueError('invalid route mode')
        depths = v['selected']['schedule']
        if type(depths) is not list or any(type(d) is not int for d in depths):
            raise ValueError('invalid schedule depths')
        k = '-'.join(map(str, depths))
        if k not in SCHEDULES:
            raise ValueError('invalid schedule')
        if mode == 'TEST':
            picks[r] = k
    if sel['status'] != ('TEST' if picks else 'REFUTED (dev only)'):
        raise ValueError('inconsistent selection mode')
    if sel['dev_sha256'] != {c: stage_b['dev_sha256'][c] for c in PRIMARY}:
        raise ValueError('dev hash mismatch')
    if sel['weights_sha256'] != expected_weights(runs):
        raise ValueError('incomplete or mismatched dev weights')
    return picks


def validate_test_hashes(hashes):
    if set(hashes) != {f'{c}/{s}' for c in PRIMARY for s in range(SEEDS)}:
        raise ValueError('incomplete or unexpected test SHA-256 grid')
    for c in PRIMARY:
        digest = hashes[f'{c}/0']
        if not isinstance(digest, str) or not re.fullmatch('[0-9a-f]{64}', digest):
            raise ValueError('invalid test SHA-256')
        if any(hashes[f'{c}/{s}'] != digest for s in range(SEEDS)):
            raise ValueError('test SHA-256 differs between seeds of a cell')


def bootstrap(z, picks, seed=57):
    rng = np.random.default_rng(seed)
    acc = {r: np.empty(REPS) for r in picks}
    cost = {r: np.empty(REPS) for r in picks}
    for b in range(REPS):
        s = rng.integers(SEEDS, size=SEEDS)
        t = rng.integers(N, size=(len(PRIMARY), N))
        pick = lambda x: np.take_along_axis(x[:, s, :], t[:, None, :], 2)  # noqa: E731
        fh, fc = pick(z['fh']), pick(z['fc']).sum()
        for r in picks:
            acc[r][b] = gain_pt(pick(z[r + 'h']), fh)
            cost[r][b] = pick(z[r + 'c']).sum() / fc
    ci = lambda v: [float(x) for x in np.percentile(v, LEVEL)]  # noqa: E731
    return {r: (ci(acc[r]), ci(cost[r])) for r in picks}


def decide():
    committed = read_json(OUT / 'selection.json')
    root = ROOT / 'results' / 'stage-b'
    try:
        stage_b = read_json(root / 'selection.json')
        runs = read_json(root / 'train.json')['runs']
        picks = validate_selection(committed, stage_b, runs)
    except (ValueError, KeyError, TypeError, AttributeError) as e:
        return {'status': f'UNRESOLVED (invalid: selection: {e})'}
    if not picks:
        return {'status': 'REFUTED (dev only)', 'routes': {r: {'status': v['status']}
                                                          for r, v in committed['routes'].items()}}
    meta = read_json(OUT / 'test-meta.json')
    try:
        sel = meta['selection']
        if sel != committed:
            raise ValueError('test-meta selection differs from committed selection.json')
        if meta['missing'] != {}:
            raise ValueError('missing processes')
        validate_weights(meta, runs)
        validate_test_hashes(meta['test_sha256'])
        rows, controls = load('test-rows.json.gz'), load('test-controls.json.gz')
        validate(rows, stage_b['budget'], SCHEDULES)
        labels = validate_controls(controls, stage_b['budget'])
        if any(labels[r['cell'], r['index']] != r['expected'] for r in rows):
            raise ValueError('row label differs from control label')
    except (ValueError, KeyError, TypeError, AttributeError, OSError, EOFError) as e:
        return {'status': f'UNRESOLVED (invalid: archive: {e})', 'selection': committed}
    wrong = sum(wrong_count(r, SCHEDULES) for r in rows) + sum(map(control_wrong, controls))
    z = arrays(rows, picks)
    posmask = z['pos'].astype(bool)
    collide = np.zeros(z['fh'].shape, dtype=bool)
    for k, c in enumerate(PRIMARY):
        for i in {i for v in meta['leakage'][c].values() for i in v}:
            collide[k, :, i - START] = True
    cis = bootstrap(z, picks)
    routes = {}
    for r, v in sel['routes'].items():
        if r not in picks:
            routes[r] = {'status': v['status']}
            continue
        acc_ci, cost_ci = cis[r]
        routes[r] = {'schedule': v['selected']['schedule'], 'status': route_status(acc_ci, cost_ci),
                     'accuracy_difference_pt': gain_pt(z[r + 'h'], z['fh']),
                     'accuracy_difference_ci975_pt': acc_ci,
                     'cost_ratio': float(z[r + 'c'].sum() / z['fc'].sum()), 'cost_ratio_ci975': cost_ci}
    cells = {}
    for k, c in enumerate(PRIMARY):
        cells[c] = {'fixed_accuracy': float(z['fh'][k].mean()),
                    'fixed_5B_accuracy': float(z['f5h'][k].mean()),
                    'fixed_5B_cost_ratio': float(z['f5c'][k].sum() / z['fc'][k].sum()),
                    'deepening_full_accuracy': float(z['df_h'][k].mean()),
                    'deepening_full_cost_ratio_vs_fixed_5B': float(z['df_c'][k].sum() / z['f5c'][k].sum()),
                    **{f'{r}_accuracy': float(z[r + 'h'][k].mean()) for r in picks},
                    **{f'{r}_cost_ratio': float(z[r + 'c'][k].sum() / z['fc'][k].sum()) for r in picks},
                    **{f'{r}_positive_coverage': float(z[r + 'h'][k][posmask[k]].mean()) for r in ('f', *picks)},
                    'fixed_accuracy_by_R': {R: float(z['fR' + R][k].mean()) for R in ('1', '2', '4', '8')},
                    **{f'{r}_stage_reached': {str(m): int((z[r + 'reach'][k] == m).sum()) for m in range(1, 6)}
                       for r in picks},
                    **{f'{r}_stage_of_success': {str(m): int((z[r + 'success'][k] == m).sum()) for m in range(1, 6)}
                       for r in picks},
                    'slice_accuracy': float(np.mean([x['slice'][0] == x['expected'] for x in controls
                                                     if x['cell'] == c])),
                    'direct_accuracy': float(np.mean([x['direct'] == x['expected'] for x in controls
                                                      if x['cell'] == c]))}
    status = overall({r: v['status'] for r, v in routes.items()}, wrong)
    return {'status': status, 'm': 2, 'replicates': REPS, 'bootstrap_seed': 57, 'routes': routes,
            'cells': cells, 'wrong_decided_all': wrong,
            'secondary': {'deepening_full_vs_fixed_5B_accuracy_pt':
                          gain_pt(z['df_h'], z['f5h']),
                          'deepening_full_vs_fixed_5B_cost_ratio': float(z['df_c'].sum() / z['f5c'].sum())},
            'non_colliding': {r: {'tasks_per_seed': int((~collide[:, 0, :]).sum()),
                                  'accuracy_difference_pt': float((z[r + 'h'] - z['fh'])[~collide].mean() * 100)
                                  if (~collide).any() else None} for r in picks},
            'leakage_collisions': {c: {k: len(v) for k, v in d.items()} for c, d in meta['leakage'].items()}}


if __name__ == '__main__':
    result = decide()
    if '--write' in sys.argv[1:]:
        path = OUT / 'decision.json'
        if path.exists():
            sys.exit(f'{path} exists; written once')
        path.write_text(json.dumps(result, indent=1, sort_keys=True) + '\n')
    print(json.dumps({k: result.get(k) for k in ('status', 'routes')}, indent=1))
