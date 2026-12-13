"""Post-merge audit of the immutable Stage B archives (#55; PR #66 follow-up). NumPy only.

Re-aggregates the original test rows under strict validation (exact key set,
integer ranges, oracle labels regenerated independently, selection and corpus
identity), compares them row for row with the separately identified frozen
replay ``results/stage-b/replay-1`` (which adds scored/reason, direct
outcomes and the status of every unbounded dev run), and reports the
secondary outputs the original decision lacked. Nothing is retuned and no
original archive is rewritten. Output: results/stage-b/audit.json.
"""
import gzip
import hashlib
import json
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from logistream.core.proof_tasks import Config, generate, least_model  # noqa: E402
from reproduction.stage_b_decision import (BASELINES, N, OUT, SEEDS, decide, interval,  # noqa: E402
                                           load, matrix, validate)

CELLS = {'G': Config(depth=8, branch=1, distractors=4, constants=20),
         'H': Config(depth=6, branch=2, distractors=3, constants=24),
         'I': Config(depth=10, branch=1, distractors=6, constants=24)}
REPLAY = OUT / 'replay-1'
KEY = ('cell', 'route', 'seed', 'depth', 'index')


def oracle(cells):
    """Labels and corpus SHA-256 regenerated from the generator and the naive fixpoint."""
    labels, sha = {}, {}
    for c in cells:
        ts = [generate('test', i, CELLS[c]) for i in range(N)]
        labels[c] = ['VERIFIED' if t.query in least_model(t.snapshot) else 'NONDERIVED' for t in ts]
        sha[c] = hashlib.sha256(''.join(t.fingerprint for t in ts).encode()).hexdigest()
    return labels, sha


def key(r):
    return tuple(r.get(k) for k in KEY)


def replay_check(rows, sel):
    meta = json.loads((REPLAY / 'meta.json').read_text())
    with gzip.open(REPLAY / 'test-rows.jsonl.gz', 'rt') as f:
        rep = [json.loads(line) for line in f]
    validate(rep, sel)
    a, b = {key(r): r for r in rows}, {key(r): r for r in rep}
    fields = ('status', 'firings', 'expected', 'w')
    diff = sum(any(a[k].get(x) != b[k].get(x) for x in fields) for k in a)
    raw = json.loads(gzip.decompress((OUT / 'dev-raw.json.gz').read_bytes()))
    dev = json.loads(gzip.decompress((REPLAY / 'dev-runs.json.gz').read_bytes()))
    dev_report = {}
    for c, runs in dev.items():
        orig = {**raw[c]['w0'], **raw[c]['cd']}
        dev_report[c] = {'runs': len(runs), 'original_runs': len(orig), 'same_keys': set(runs) == set(orig),
                         'not_verified': sum(s != 'VERIFIED' for s, _ in runs.values()),
                         'firings_mismatch': sum(orig.get(k) != f for k, (_, f) in runs.items())}
    return meta, rep, {'replay_id': meta['replay_id'], 'code_commit': meta['code_commit'],
                       'missing_processes': meta['missing'], 'rows': len(rep),
                       'rows_differing_from_original': diff, 'dev': dev_report,
                       'selection_identical': meta['selection'] == sel,
                       'test_sha256_identical': meta['test_sha256'] == json.loads(
                           (OUT / 'test-meta.json').read_text())['test_sha256']}


def route_stats(rows, labels, cells, rep=None):
    out = {}
    scored = {key(r): r['scored'] for r in rep} if rep else {}
    for c in cells:
        out[c] = {}
        for route in BASELINES + ('w0', 'cd', 'w_margin'):
            rs = [r for r in rows if r['cell'] == c and r['route'] == route]
            for R in sorted({r.get('depth') for r in rs}, key=lambda x: x or 0):
                sub = [r for r in rs if r.get('depth') == R]
                name = route if route != 'w0' else f'w0/R{R}'
                st = {'rows': len(sub),
                      'accuracy': float(np.mean([r['status'] == labels[c][r['index']] for r in sub])),
                      'unknown_fraction': float(np.mean([r['status'] == 'UNKNOWN' for r in sub])),
                      'mean_firings': float(np.mean([r['firings'] for r in sub])),
                      'wrong_decided_vs_oracle': sum(r['status'] not in ('UNKNOWN', labels[c][r['index']])
                                                     for r in sub)}
                if scored:
                    st['mean_scored'] = float(np.mean([scored[key(r)] for r in sub]))
                out[c][name] = st
    return out


def slice_intervals(rows, sel):
    cells, Rs = sel['included_cells'], sel['R_star']
    sl = np.zeros((len(cells), N))
    for r in rows:
        if r['route'] == 'slice':
            sl[cells.index(r['cell']), r['index']] = r['status'] == r['expected']
    out = {}
    for name, pick in (('cd', lambda r: r['route'] == 'cd'),
                       ('w0', lambda r: r['route'] == 'w0' and r['depth'] == Rs)):
        m = matrix(rows, cells, pick)
        for k, c in enumerate(cells):
            d = (m[k:k + 1] - sl[k:k + 1, None, :]) * 100
            out[f'{c}/{name}_minus_slice'] = {'point_pt': float(d.mean()), 'ci95_pt': interval(d)}
    return out


def audit():
    meta = json.loads((OUT / 'test-meta.json').read_text())
    sel = json.loads((OUT / 'selection.json').read_text())
    rows = load()
    cells = sel['included_cells']
    labels, sha = oracle(cells)
    validate(rows, sel, labels)
    saved = json.loads((OUT / 'decision.json').read_text())
    redo = json.loads(json.dumps(decide(rows, meta, labels)))
    collisions = {c: len(v) for c, v in meta['leakage_collisions'].items()}
    result = {
        'scope': ('Narrow threshold refutation: CD minus w=0 is below the preregistered +3 pt. '
                  'This does not show absence of any effect and does not test the separate '
                  '25% iteration-reduction objective.'),
        'validation': {'exact_key_set': True, 'oracle_labels_regenerated': True,
                       'selection_identical': meta['selection'] == sel,
                       'test_sha256_identical': meta['test_sha256'] == sha,
                       'decision_identical': redo == saved},
        'primary': {'status': redo['status'], 'difference_pt': redo['primary_difference_pt'],
                    'ci95_pt': redo['ci95_pt']},
        'leakage': {'collisions': collisions,
                    'stratified': 'no collisions in any cell: the non-colliding stratum is the full test set'
                    if not any(collisions.values()) else 'see collision indices in test-meta.json'},
        'slice_comparison': slice_intervals(rows, sel),
    }
    rep = None
    if REPLAY.exists():
        rmeta, rep, result['replay'] = replay_check(rows, sel)
        result['direct'] = {c: {'accuracy': float(np.mean([a == b for a, b in zip(rmeta['direct'][c], labels[c])])),
                                'wrong_decided': sum(a not in ('UNKNOWN', b) for a, b in
                                                     zip(rmeta['direct'][c], labels[c]))} for c in cells}
        reasons = {}
        for r in rep:
            reasons.setdefault(r['cell'], {}).setdefault(r['reason'] or 'none', 0)
            reasons[r['cell']][r['reason'] or 'none'] += 1
        result['reasons'] = reasons
    result['routes'] = route_stats(rows, labels, cells, rep)
    result['seeds'], result['tasks_per_cell'] = SEEDS, N
    return result


if __name__ == '__main__':
    res = audit()
    (OUT / 'audit.json').write_text(json.dumps(res, indent=1, sort_keys=True) + '\n')
    print(json.dumps({k: res[k] for k in ('validation', 'primary', 'replay')}, indent=1))
