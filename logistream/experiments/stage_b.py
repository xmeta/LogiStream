"""Phase 6 Stage B (#55 confirmatory), frozen manifest docs/phase6-stage-b.md.

    python -m logistream.experiments.stage_b train   # 20 perdepth seeds (Stage A recipe)
    python -m logistream.experiments.stage_b dev     # selection (section 5), writes selection.json
    python -m logistream.experiments.stage_b test    # only after selection.json is committed

Per-depth logits l_1..l_16 are computed once per query. All routes use
guided_search.search with fair_every=0. On dev every route is run once with
an unbounded budget; the outcome at budget B is the unbounded outcome if it
needed <= B firings and UNKNOWN otherwise (deterministic orders; tested for
baseline orders in test_guided_search and for model orders in
test_stage_b_results).
On test every route is run at its cell budget.
"""
import gzip
import hashlib
import json
import sys
import time
from pathlib import Path

import numpy as np
import torch

from logistream.core.contrastive_guidance import contrast, w_margin
from logistream.core.demand_core import Index
from logistream.core.guided_search import search
from logistream.core.proof_tasks import Config, generate, least_model, shape
from logistream.experiments import stage_a_model as A
from logistream.experiments.stage_a_baselines import GRID as TRAIN_GRID, orders

OUT = Path(__file__).resolve().parents[2] / 'results' / 'stage-b'
CELLS = {'G': Config(depth=8, branch=1, distractors=4, constants=20),
         'H': Config(depth=6, branch=2, distractors=3, constants=24),
         'I': Config(depth=10, branch=1, distractors=6, constants=24)}
SEEDS = range(20)
DEPTHS = (1, 2, 4, 8, 16)
JS = (1, 2, 4, 8)
WS = (0.25, 0.5, 1, 2)
WMAX, M0 = (0.5, 1, 2), (0.5, 1, 2)
BUDGETS = (8, 12, 16, 24, 32, 48, 64, 96, 128, 192, 256)
DEV = range(200, 400)
TEST = range(500)
UNBOUNDED = 10**9


def _train_seed(seed):
    torch.set_num_threads(1)
    batches = list(A.stream(seed))
    digest = hashlib.sha256(''.join(t.fingerprint for b in batches for t in b).encode()).hexdigest()
    model, info = A.train(seed, 'perdepth', [A.batch(b) for b in batches], 'cpu')
    A.save(model, OUT / f'perdepth-seed{seed}.npz')
    return {'seed': seed, 'train_stream_sha256': digest, 'weights_sha256': A.weights_sha(model), **info}


def cmd_train():
    from multiprocessing import Pool
    OUT.mkdir(parents=True, exist_ok=True)
    stage_a = {(r['seed'], r['variant']): r['weights_sha256']
               for r in json.loads((A.OUT / 'train.json').read_text())['runs']}
    with Pool(4) as pool:  # one thread per process; each run is an independent process
        runs = pool.map(_train_seed, list(SEEDS))
    for r in runs:
        r['matches_stage_a'] = stage_a[r['seed'], 'perdepth'] == r['weights_sha256'] if r['seed'] < 5 else None
    meta = {'torch': torch.__version__, 'device': 'cpu', 'variant': 'perdepth', 'runs': runs}
    (OUT / 'train.json').write_text(json.dumps(meta, indent=1, sort_keys=True) + '\n')


@torch.no_grad()
def hidden_cd(model, task, R, j, w):
    """Hidden-space contrast h_CD = h_R + w (h_R - h_j) on the head input; no LayerNorm re-applied."""
    x, head, body, _, _ = A.batch([task], labels=False)
    h, mask, states = model.embed(x), body >= 0, []
    for _ in range(R):
        hh, mean, mx = model.rule_state(h, head, body)
        m = model.message(torch.cat((hh, mean, mx), -1))
        down = torch.zeros_like(h).index_add_(0, body[mask], m.repeat_interleave(mask.sum(1), 0))
        up = torch.zeros_like(h).index_add_(0, head, m)
        h = model.norm(h + model.update(torch.cat((h, down, up), -1)))
        hh, mean, _ = model.rule_state(h, head, body)
        states.append(torch.cat((hh, mean), -1).double())
    s = states[R - 1] + w * (states[R - 1] - states[j - 1])
    return (s @ model.head.weight.double().T + model.head.bias.double()).squeeze(-1).tolist()


def models():
    return {s: A.load(OUT / f'perdepth-seed{s}.npz') for s in SEEDS}


@torch.no_grad()
def logits(model, task):
    x, head, body, _, _ = A.batch([task], labels=False)
    return [l.double().tolist() for l in model(x, head, body, max(DEPTHS))]


def run(task, scores, budget):
    r = search(task.snapshot, task.query, lambda st, ids: [scores[k] for k in ids], budget=budget)
    return r.status, r.firings


def tasks(split, indices, cells=None):
    out = {}
    for c in cells or CELLS:
        cfg = CELLS[c]
        ts = [generate(split, i, cfg) for i in indices]
        out[c] = [(t, t.query in least_model(t.snapshot)) for t in ts]
    return out


def digest(ts):
    return hashlib.sha256(''.join(t.fingerprint for t, _ in ts).encode()).hexdigest()


def _dev_cell(c):
    """Unbounded runs on dev positives of one cell (one evaluation process)."""
    torch.set_num_threads(1)
    ms, t0 = models(), time.perf_counter()
    ts = [(i, t) for i, (t, y) in enumerate(tasks('dev', DEV, [c])[c]) if y]
    w0, cd = {}, {}
    for i, t in ts:
        for s, m in ms.items():
            L = logits(m, t)
            for R in DEPTHS:
                w0[f'{i}/{s}/{R}'] = run(t, L[R - 1], UNBOUNDED)[1]
                for j in JS:
                    if j < R:
                        for w in WS:
                            cd[f'{i}/{s}/{R}/{j}/{w}'] = run(t, contrast(L[R - 1], L[j - 1], w), UNBOUNDED)[1]
    return c, {'positives': [i for i, _ in ts], 'w0': w0, 'cd': cd, 'seconds': time.perf_counter() - t0}


def _margin_cell(args):
    c, Rs, j, b = args
    torch.set_num_threads(1)
    ms = models()
    hits = {(a, m0): [0] * len(SEEDS) for a in WMAX for m0 in M0}
    ts = [t for t, y in tasks('dev', DEV, [c])[c] if y]
    for t in ts:
        for s, m in ms.items():
            L = logits(m, t)
            for (a, m0) in hits:
                ww = w_margin(L[Rs - 1], a, m0)
                hits[a, m0][s] += run(t, contrast(L[Rs - 1], L[j - 1], ww), b)[0] == 'VERIFIED'
    return c, {f'{a}/{m0}': [h / len(ts) for h in v] for (a, m0), v in hits.items()}


def cmd_dev():
    from multiprocessing import Pool
    with Pool(len(CELLS)) as pool:
        raw = dict(pool.map(_dev_cell, list(CELLS)))
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / 'dev-raw.json.gz').write_bytes(gzip.compress(json.dumps(raw, sort_keys=True).encode(), mtime=0))
    pos = {c: raw[c]['positives'] for c in CELLS}

    def cover(c, key, b):  # seed-mean positive coverage at budget b
        table = raw[c]['w0'] if len(key) == 1 else raw[c]['cd']
        return float(np.mean([np.mean([table['/'.join(map(str, (i, s) + key))] <= b for i in pos[c]])
                              for s in SEEDS]))
    fire = {R: float(np.mean([np.mean([raw[c]['w0'][f'{i}/{s}/{R}'] for i in pos[c] for s in SEEDS])
                              for c in CELLS])) for R in DEPTHS}
    Rs = min(DEPTHS, key=lambda R: (fire[R], R))
    budget = {c: next((b for b in BUDGETS if 0.5 <= cover(c, (Rs,), b) <= 0.95), None) for c in CELLS}
    included = [c for c in CELLS if budget[c] is not None]
    sel = {'R_star': Rs, 'mean_positive_firings_by_R': {str(R): fire[R] for R in DEPTHS},
           'budget': budget, 'included_cells': included, 'dev_indices': [DEV.start, DEV.stop - 1],
           'positives': {c: len(pos[c]) for c in CELLS},
           'dev_sha256': {c: digest(tasks('dev', DEV, [c])[c]) for c in CELLS},
           'process_seconds': {c: raw[c]['seconds'] for c in CELLS}}
    if Rs == 1 or not included:
        sel['status'] = 'UNRESOLVED (no testable configuration)'
    else:
        base = {c: cover(c, (Rs,), budget[c]) for c in included}
        gains = {(j, w): float(np.mean([cover(c, (Rs, j, w), budget[c]) - base[c] for c in included]))
                 for j in JS if j < Rs for w in WS}
        j, w = max(gains, key=lambda k: (gains[k], -k[1], k[0]))
        sel.update(j=j, w=w, dev_gain_positive_coverage=gains[j, w],
                   dev_base_positive_coverage=base,
                   gains={f'j{a}/w{b}': g for (a, b), g in sorted(gains.items())})
        with Pool(len(included)) as pool:
            wm_raw = dict(pool.map(_margin_cell, [(c, Rs, j, budget[c]) for c in included]))
        wm = {k: float(np.mean([np.mean(wm_raw[c][k]) - base[c] for c in included])) for k in wm_raw[included[0]]}
        key = max(wm, key=lambda k: (wm[k], -float(k.split('/')[0]), -float(k.split('/')[1])))
        sel.update(w_max=float(key.split('/')[0]), m0=float(key.split('/')[1]), w_margin_gains=wm)
    (OUT / 'selection.json').write_text(json.dumps(sel, indent=1, sort_keys=True) + '\n')
    return sel


def _test_cell(c):
    torch.set_num_threads(1)
    sel = json.loads((OUT / 'selection.json').read_text())
    Rs, j, w, b = sel['R_star'], sel['j'], sel['w'], sel['budget'][c]
    ms, rows, timing, equiv, t0 = models(), [], [], [], time.perf_counter()
    data = tasks('test', TEST, [c])[c]
    for i, (t, y) in enumerate(data):
        base = {'cell': c, 'index': i, 'expected': 'VERIFIED' if y else 'NONDERIVED'}
        for name, order in orders(t).items():
            r = search(t.snapshot, t.query, order, budget=b)
            rows.append({**base, 'route': name, 'status': r.status, 'firings': r.firings})
        for s, m in ms.items():
            L = logits(m, t)
            for R in DEPTHS:
                st, f = run(t, L[R - 1], b)
                rows.append({**base, 'route': 'w0', 'seed': s, 'depth': R, 'status': st, 'firings': f})
            st, f = run(t, contrast(L[Rs - 1], L[j - 1], w), b)
            rows.append({**base, 'route': 'cd', 'seed': s, 'depth': Rs, 'status': st, 'firings': f})
            ww = w_margin(L[Rs - 1], sel['w_max'], sel['m0'])
            st, f = run(t, contrast(L[Rs - 1], L[j - 1], ww), b)
            rows.append({**base, 'route': 'w_margin', 'seed': s, 'depth': Rs, 'w': ww, 'status': st, 'firings': f})
        if i < 50:  # hidden/logit equivalence on seed 0
            L = logits(ms[0], t)
            hid = hidden_cd(ms[0], t, Rs, j, w)
            equiv.append(max(abs(a - b) for a, b in zip(hid, contrast(L[Rs - 1], L[j - 1], w))))
        if i < 100:  # secondary timing, model and direct alternately
            a = time.perf_counter(); logits(ms[0], t); tm = time.perf_counter() - a
            a = time.perf_counter(); Index(t.snapshot).checked(t.query); td = time.perf_counter() - a
            timing.append((tm, td))
    return c, {'rows': rows, 'timing': timing, 'hidden_logit_max_abs_diff': max(equiv), 'sha256': digest(data), 'positives': sum(y for _, y in data),
               'shapes': [shape(t.snapshot, t.query) for t, _ in data], 'seconds': time.perf_counter() - t0}


def cmd_test():
    from multiprocessing import Pool
    sel = json.loads((OUT / 'selection.json').read_text())
    if 'j' not in sel:
        sys.exit('no testable configuration; primary comparison not run')
    with Pool(len(sel['included_cells'])) as pool:
        res = dict(pool.map(_test_cell, sel['included_cells']))
    wanted = {h for r in res.values() for h in r['shapes']}
    hit = {shape(g.snapshot, g.query) for cfg in TRAIN_GRID for k in range(64000)
           for g in [generate('train', k, cfg)]} & wanted
    rows = [row for c in sel['included_cells'] for row in res[c]['rows']]
    timing = [x for c in sel['included_cells'] for x in res[c]['timing']]
    meta = {'selection': sel,
            'test_sha256': {c: r['sha256'] for c, r in res.items()},
            'positives': {c: r['positives'] for c, r in res.items()},
            'process_seconds': {c: r['seconds'] for c, r in res.items()},
            'hidden_logit_max_abs_diff': {c: r['hidden_logit_max_abs_diff'] for c, r in res.items()},
            'leakage_collisions': {c: [i for i, h in enumerate(r['shapes']) if h in hit] for c, r in res.items()},
            'environment': {'timing_median_ms': {
                'model_logits_R16': float(np.median([a for a, _ in timing]) * 1e3),
                'direct': float(np.median([b for _, b in timing]) * 1e3)}, 'torch': torch.__version__}}
    data = ''.join(json.dumps(r, sort_keys=True) + '\n' for r in rows).encode()
    (OUT / 'test-rows.jsonl.gz').write_bytes(gzip.compress(data, mtime=0))
    (OUT / 'test-meta.json').write_text(json.dumps(meta, indent=1, sort_keys=True) + '\n')


if __name__ == '__main__':
    cmd = sys.argv[1] if len(sys.argv) > 1 else ''
    {'train': cmd_train, 'dev': lambda: print(json.dumps(cmd_dev(), indent=1, default=float)),
     'test': cmd_test}.get(cmd, lambda: sys.exit(__doc__))()
