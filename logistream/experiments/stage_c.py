"""Phase 6 Stage C (#56 adaptive recurrent depth), frozen manifest docs/phase6-stage-c.md.

    python -m logistream.experiments.stage_c dev    # calibration (section 5), writes selection.json
    python -m logistream.experiments.stage_c test   # only after results/stage-c/selection.json is committed

Reuses the Stage B weights (hash-checked against results/stage-b/train.json)
and budgets. Every query runs the shared block to the cap once; the stop
depth of each threshold pair is read off the trace with
adaptive_depth.stop_from_trace (tested equal to the lazy rule), and the
search at every depth r = 1..16 is run once at the cell budget, so each
route's outcome is the outcome at its depth. Costs follow manifest section 4.
One fresh process per (cell, seed), each under a 900 s ceiling.
"""
import gzip
import hashlib
import json
import subprocess
import sys
import time
from pathlib import Path

import numpy as np
import torch

from logistream.core import adaptive_depth as AD
from logistream.core.demand_core import Index
from logistream.core.guided_search import search
from logistream.core.proof_tasks import generate, least_model, shape
from logistream.experiments import stage_a_model as A
from logistream.experiments import stage_b as B
from logistream.experiments.stage_a_baselines import GRID as STAGE_A_GRID, orders

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / 'results' / 'stage-c'
CAP = AD.CAP
SEEDS = range(20)
DEV = range(200, 400)
TEST = range(500, 1000)
GRID = (0.003, 0.01, 0.03, 0.1, 0.15, 0.2, 0.3)
ADMISSIBLE_PT = -0.5
TARGET = 0.90
STAGES = (1, 2, 4, 8, 16)
TIMED = 20
SHIFT = dict(zip(A.CELLS, STAGE_A_GRID))  # Stage A cells for the secondary shift check


def stage_b_selection():
    return json.loads((B.OUT / 'selection.json').read_text())


def cells():
    """name -> (config, budget); G/H/I primary, A..F secondary shift."""
    sel = stage_b_selection()
    out = {c: (B.CELLS[c], sel['budget'][c]) for c in sel['included_cells']}
    out.update({c: (SHIFT[c], A.BUDGET[c]) for c in A.CELLS})
    return out


PRIMARY = ('G', 'H', 'I')


def load_seed(seed):
    """One Stage B seed, refused unless its weights hash matches results/stage-b/train.json."""
    want = {r['seed']: r['weights_sha256'] for r in json.loads((B.OUT / 'train.json').read_text())['runs']}
    m = A.load(B.OUT / f'perdepth-seed{seed}.npz')
    got = A.weights_sha(m)
    if want.get(seed) != got:
        raise RuntimeError(f'weights of seed {seed} differ from Stage B train.json')
    return m, got


@torch.no_grad()
def loops(model, task):
    """Lazily yield (h_r, l_r) for r = 1.. : LayerNorm output (a x D) and head logits, float32 forward."""
    x, head, body, _, _ = A.batch([task], labels=False)
    h, mask = model.embed(x), body >= 0
    while True:
        hh, mean, mx = model.rule_state(h, head, body)
        m = model.message(torch.cat((hh, mean, mx), -1))
        down = torch.zeros_like(h).index_add_(0, body[mask], m.repeat_interleave(mask.sum(1), 0))
        up = torch.zeros_like(h).index_add_(0, head, m)
        h = model.norm(h + model.update(torch.cat((h, down, up), -1)))
        hh, mean, _ = model.rule_state(h, head, body)
        yield h.numpy(), model.head(torch.cat((hh, mean), -1)).squeeze(-1).double().tolist()


def trace_all(model, task):
    it = loops(model, task)
    hs, ls = zip(*(next(it) for _ in range(CAP)))
    trace = [(AD.delta(hs[k - 1], hs[k]), AD.change(ls[k - 1], ls[k])) for k in range(1, CAP)]
    return hs[0].shape[0], list(ls), trace


def outcome(task, scores, budget):
    r = search(task.snapshot, task.query, lambda st, ids: [scores[k] for k in ids], budget=budget)
    return [r.status, r.firings]


def digest(ts):
    return hashlib.sha256(''.join(t.fingerprint for t in ts).encode()).hexdigest()


def split_tasks(split, indices, cell):
    cfg, _ = cells()[cell]
    return [generate(split, i, cfg) for i in indices]


def _run(args):
    """One (cell, seed) process: per-task trace, outcomes at r = 1..16, controls on seed 0."""
    split, cell, seed, timing = args
    torch.set_num_threads(1)
    t0 = time.perf_counter()
    model, wsha = load_seed(seed)
    _, budget = cells()[cell]
    ts = split_tasks(split, DEV if split == 'dev' else TEST, cell)
    rows, controls, times = [], [], []
    for i, t in zip(DEV if split == 'dev' else TEST, ts):
        expected = 'VERIFIED' if t.query in least_model(t.snapshot) else 'NONDERIVED'
        a, L, trace = trace_all(model, t)
        rows.append({'cell': cell, 'seed': seed, 'index': i, 'a': a, 'n': len(L[0]), 'expected': expected,
                     'trace': trace, 'out': [outcome(t, L[r], budget) for r in range(CAP)]})
        if seed == 0:
            r = search(t.snapshot, t.query, orders(t)['slice'], budget=budget)
            a0 = time.perf_counter()
            st, _, _ = Index(t.snapshot).checked(t.query)
            controls.append({'cell': cell, 'index': i, 'expected': expected, 'slice': [r.status, r.firings],
                             'direct': 'VERIFIED' if st == 'PROVED' else st,
                             'direct_ms': (time.perf_counter() - a0) * 1e3})
    if timing:  # observation only: warm-up discarded, route order by seed parity
        td, tc = timing
        for k, t in enumerate(ts[:TIMED + 1]):
            pair = []
            for route in (('fixed', 'adaptive') if seed % 2 == 0 else ('adaptive', 'fixed')):
                a0 = time.perf_counter()
                if route == 'fixed':
                    it = loops(model, t)
                    for _ in range(CAP):
                        next(it)
                else:
                    AD.adaptive(loops(model, t), td, tc)
                pair.append((route, (time.perf_counter() - a0) * 1e3))
            if k:
                times.append(dict(pair))
    return {'rows': rows, 'controls': controls, 'timing_ms': times, 'weights_sha256': wsha,
            'sha256': digest(ts), 'shapes': [shape(t.snapshot, t.query) for t in ts] if seed == 0 else None,
            'seconds': time.perf_counter() - t0}


def run_split(split, cell_names, timing=None):
    jobs = [(split, c, s, timing) for c in cell_names for s in SEEDS]
    done, missing = B.bounded_map(_run, jobs, 4)
    name = lambda j: f'{j[1]}/{j[2]}'  # noqa: E731
    return {name(j): v for j, v in done.items()}, {name(j): v for j, v in missing.items()}


# ---- route accounting (shared by dev calibration and the NumPy-only decision) ----

def fixed_route(row):
    st, f = row['out'][CAP - 1]
    return st, AD.cost_fixed(row['a'], row['n'], f)


def adaptive_route(row, td, tc):
    r = AD.stop_from_trace([tuple(x) for x in row['trace']], td, tc)
    st, f = row['out'][r - 1]
    return st, AD.cost_adaptive(row['a'], row['n'], r, f), r


def deepening_route(row):
    total, heads = 0, 0
    for R in STAGES:
        st, f = row['out'][R - 1]
        total, heads = total + f, heads + 1
        if st in ('VERIFIED', 'NONDERIVED'):
            break
    return st, AD.cost_deepening(row['a'], row['n'], R, heads, total)


def calibrate(rows):
    """Section 5 on dev rows of the primary cells: 49 pairs, admissible >= -0.5 pt, lowest ratio."""
    pairs = {}
    for td in GRID:
        for tc in GRID:
            acc, fc, ac = {c: [] for c in PRIMARY}, 0, 0
            for r in rows:
                sf, cf = fixed_route(r)
                sa, ca, _ = adaptive_route(r, td, tc)
                acc[r['cell']].append((sa == r['expected']) - (sf == r['expected']))
                fc, ac = fc + cf, ac + ca
            pairs[f'{td}/{tc}'] = {'tau_d': td, 'tau_c': tc, 'cost_ratio': ac / fc,
                                   'accuracy_difference_pt': float(np.mean([np.mean(v) for v in acc.values()]) * 100)}
    ok = [p for p in pairs.values() if p['accuracy_difference_pt'] >= ADMISSIBLE_PT]
    best = min(ok, key=lambda p: (p['cost_ratio'], p['tau_d'], p['tau_c'])) if ok else None
    if best is None:
        status = 'REFUTED (dev only): no admissible stop rule'
    elif best['cost_ratio'] >= TARGET:
        status = 'REFUTED (dev only): selected dev cost ratio >= 0.90'
    else:
        status = 'TEST'
    return {'pairs': pairs, 'selected': best, 'status': status}


def write_once(path, data):
    if path.exists():
        sys.exit(f'{path} exists; Stage C archives are written once')
    path.write_bytes(data)


def gz_json(obj):
    return gzip.compress(json.dumps(obj, sort_keys=True).encode(), mtime=0)


def check_dev_hashes(res):
    want = stage_b_selection()['dev_sha256']
    for c in PRIMARY:
        got = {res[f'{c}/{s}']['sha256'] for s in SEEDS if f'{c}/{s}' in res}
        if got != {want[c]}:
            sys.exit(f'dev SHA-256 of cell {c} differs from Stage B selection.json')


def cmd_dev():
    OUT.mkdir(parents=True, exist_ok=True)
    res, missing = run_split('dev', PRIMARY)
    if missing:
        sel = {'status': 'UNRESOLVED (missing dev process)', 'missing': missing}
    else:
        check_dev_hashes(res)
        rows = [r for k in sorted(res) for r in res[k]['rows']]
        sel = calibrate(rows)
        sel.update(dev_indices=[DEV.start, DEV.stop - 1],
                   dev_sha256={c: res[f'{c}/0']['sha256'] for c in PRIMARY},
                   weights_sha256={str(s): res[f'G/{s}']['weights_sha256'] for s in SEEDS},
                   process_seconds={k: v['seconds'] for k, v in res.items()})
        write_once(OUT / 'dev-rows.json.gz', gz_json(rows))
    write_once(OUT / 'selection.json', (json.dumps(sel, indent=1, sort_keys=True) + '\n').encode())
    return sel


def committed(path):
    rel = str(path.relative_to(ROOT))
    tracked = subprocess.run(['git', 'ls-files', '--error-unmatch', rel], cwd=ROOT, capture_output=True)
    clean = subprocess.run(['git', 'diff', '--quiet', 'HEAD', '--', rel], cwd=ROOT)
    return tracked.returncode == 0 and clean.returncode == 0


def leakage(shapes_by_cell):
    """shape collisions with Stage A train 0..63,999, and per family with earlier test ranges."""
    wanted = {h for v in shapes_by_cell.values() for h in v}
    train = {h for cfg in STAGE_A_GRID for k in range(A.TRAIN_INDICES)
             for g in [generate('train', k, cfg)] for h in [shape(g.snapshot, g.query)] if h in wanted}
    out = {}
    for c, v in shapes_by_cell.items():
        cfg, _ = cells()[c]
        earlier = {shape(g.snapshot, g.query) for g in (generate('test', k, cfg) for k in range(500))}
        out[c] = {'train': [i for i, h in zip(TEST, v) if h in train],
                  'earlier_test': [i for i, h in zip(TEST, v) if h in earlier]}
    return out


def cmd_test():
    sel_path = OUT / 'selection.json'
    sel = json.loads(sel_path.read_text())
    if sel.get('status') != 'TEST':
        sys.exit(f'no test: {sel.get("status")}')
    if not committed(sel_path):
        sys.exit('commit results/stage-c/selection.json before generating test')
    td, tc = sel['selected']['tau_d'], sel['selected']['tau_c']
    res, missing = run_split('test', list(cells()), timing=(td, tc))
    rows = [r for k in sorted(res) for r in res[k]['rows']]
    controls = [r for k in sorted(res) for r in res[k]['controls']]
    shapes = {c: res[f'{c}/0']['shapes'] for c in cells() if f'{c}/0' in res}
    meta = {'selection': sel, 'missing': missing,
            'test_indices': [TEST.start, TEST.stop - 1],
            'test_sha256': {c: res[f'{c}/0']['sha256'] for c in cells() if f'{c}/0' in res},
            'weights_sha256': {k: v['weights_sha256'] for k, v in res.items()},
            'process_seconds': {k: v['seconds'] for k, v in res.items()},
            'leakage': leakage(shapes),
            'timing_ms': {k: v['timing_ms'] for k, v in res.items()},
            'torch': torch.__version__}
    write_once(OUT / 'test-rows.json.gz', gz_json(rows))
    write_once(OUT / 'test-controls.json.gz', gz_json(controls))
    write_once(OUT / 'test-meta.json', (json.dumps(meta, indent=1, sort_keys=True) + '\n').encode())


if __name__ == '__main__':
    cmd = sys.argv[1] if len(sys.argv) > 1 else ''
    {'dev': lambda: print(json.dumps({k: v for k, v in cmd_dev().items() if k != 'pairs'}, indent=1)),
     'test': cmd_test}.get(cmd, lambda: sys.exit(__doc__))()
