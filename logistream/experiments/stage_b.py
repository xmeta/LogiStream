"""Phase 6 Stage B (#55 confirmatory), frozen manifest docs/phase6-stage-b.md.

    python -m logistream.experiments.stage_b train   # 20 perdepth seeds (Stage A recipe)
    python -m logistream.experiments.stage_b dev     # selection (section 5), writes selection.json
    python -m logistream.experiments.stage_b test    # only after selection.json is committed
    python -m logistream.experiments.stage_b replay  # frozen replay-1 (post-merge audit, never overwrites)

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
CEILING = 900  # seconds per evaluation process (manifest section 6)
REPLAY = OUT / 'replay-1'


def bounded_map(fn, items, processes):
    """Pool map that records, instead of hiding, a process over CEILING or a failure.

    Returns ({item: result}, {item: reason}). Every evaluation task reports its
    own duration and any task over CEILING is recorded as missing after it
    ends; the parent waits at most CEILING per scheduling round overall, and
    once that deadline passes every unfinished task is recorded as a timeout
    and the pool is terminated. Both failure modes err towards missing
    evidence, which the callers turn into UNRESOLVED.
    """
    from multiprocessing import Pool
    from multiprocessing.context import TimeoutError as PoolTimeout
    items, done, missing = list(items), {}, {}
    rounds = -(-len(items) // processes)
    with Pool(processes) as pool:
        jobs = {x: pool.apply_async(_timed, (fn, x)) for x in items}
        deadline = time.monotonic() + CEILING * rounds
        for x, job in jobs.items():
            try:
                seconds, out = job.get(timeout=max(0.0, deadline - time.monotonic()))
            except PoolTimeout:
                missing[x] = 'timeout'
                continue
            except Exception as e:  # recorded, never dropped
                missing[x] = f'error: {type(e).__name__}: {e}'
                continue
            if seconds > CEILING:
                missing[x] = f'over ceiling ({seconds:.1f} s)'
            else:
                done[x] = out
        if missing:
            pool.terminate()
    return done, missing


def _timed(fn, x):
    t0 = time.perf_counter()
    out = fn(x)
    return time.perf_counter() - t0, out


def _train_seed(seed):
    torch.set_num_threads(1)
    batches = list(A.stream(seed))
    digest = hashlib.sha256(''.join(t.fingerprint for b in batches for t in b).encode()).hexdigest()
    model, info = A.train(seed, 'perdepth', [A.batch(b) for b in batches], 'cpu')
    A.save(model, OUT / f'perdepth-seed{seed}.npz')
    return {'seed': seed, 'train_stream_sha256': digest, 'weights_sha256': A.weights_sha(model), **info}


def cmd_train():
    OUT.mkdir(parents=True, exist_ok=True)
    stage_a = {(r['seed'], r['variant']): r['weights_sha256']
               for r in json.loads((A.OUT / 'train.json').read_text())['runs']}
    done, missing = bounded_map(_train_seed, SEEDS, 4)  # one thread per process
    runs = [done[s] for s in SEEDS if s in done]
    for r in runs:
        r['matches_stage_a'] = stage_a[r['seed'], 'perdepth'] == r['weights_sha256'] if r['seed'] < 5 else None
    meta = {'torch': torch.__version__, 'device': 'cpu', 'variant': 'perdepth', 'runs': runs}
    if missing:
        meta['missing_seeds'] = {str(k): v for k, v in missing.items()}  # makes the run UNRESOLVED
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
    """The 20 trained seeds; refuses a training run with missing seeds or changed weights."""
    train = json.loads((OUT / 'train.json').read_text())
    if train.get('missing_seeds'):
        sys.exit(f'UNRESOLVED: missing training seeds {sorted(train["missing_seeds"])}')
    want = {r['seed']: r['weights_sha256'] for r in train['runs']}
    ms = {s: A.load(OUT / f'perdepth-seed{s}.npz') for s in SEEDS}
    bad = [s for s in SEEDS if want.get(s) != A.weights_sha(ms[s])]
    if bad:
        sys.exit(f'UNRESOLVED: weights differ from train.json for seeds {bad}')
    return ms


@torch.no_grad()
def logits(model, task):
    x, head, body, _, _ = A.batch([task], labels=False)
    return [l.double().tolist() for l in model(x, head, body, max(DEPTHS))]


def run(task, scores, budget):
    r = search(task.snapshot, task.query, lambda st, ids: [scores[k] for k in ids], budget=budget)
    return r.status, r.firings


def run_full(task, scores, budget):
    return search(task.snapshot, task.query, lambda st, ids: [scores[k] for k in ids], budget=budget)


def proof_firings(task, scores):
    """Firings to the first proof of an unbounded run; None unless the run is VERIFIED."""
    st, f = run(task, scores, UNBOUNDED)
    return f if st == 'VERIFIED' else None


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
                w0[f'{i}/{s}/{R}'] = proof_firings(t, L[R - 1])
                for j in JS:
                    if j < R:
                        for w in WS:
                            cd[f'{i}/{s}/{R}/{j}/{w}'] = proof_firings(t, contrast(L[R - 1], L[j - 1], w))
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


def _hit(firings, b):
    return firings is not None and firings <= b


def select_depth(raw):
    """R*, budgets and included cells from unbounded dev runs (manifest section 5).

    Any unbounded run that did not reach VERIFIED (stored as None) makes the
    selection UNRESOLVED before any firing is averaged or counted as a hit.
    Returns (selection dict, cover function).
    """
    pos = {c: raw[c]['positives'] for c in CELLS}
    unverified = sum(v is None for c in CELLS for t in ('w0', 'cd') for v in raw[c][t].values())
    sel = {'positives': {c: len(pos[c]) for c in CELLS}, 'unverified_unbounded_runs': unverified}
    if unverified:
        sel['status'] = 'UNRESOLVED (unbounded dev run not VERIFIED)'
        return sel, None

    def cover(c, key, b):  # seed-mean positive coverage at budget b
        table = raw[c]['w0'] if len(key) == 1 else raw[c]['cd']
        return float(np.mean([np.mean([_hit(table['/'.join(map(str, (i, s) + key))], b) for i in pos[c]])
                              for s in SEEDS]))
    fire = {R: float(np.mean([np.mean([raw[c]['w0'][f'{i}/{s}/{R}'] for i in pos[c] for s in SEEDS])
                              for c in CELLS])) for R in DEPTHS}
    Rs = min(DEPTHS, key=lambda R: (fire[R], R))
    budget = {c: next((b for b in BUDGETS if 0.5 <= cover(c, (Rs,), b) <= 0.95), None) for c in CELLS}
    sel.update(R_star=Rs, mean_positive_firings_by_R={str(R): fire[R] for R in DEPTHS},
               budget=budget, included_cells=[c for c in CELLS if budget[c] is not None])
    return sel, cover


def cmd_dev():
    done, missing = bounded_map(_dev_cell, CELLS, len(CELLS))
    if missing:
        sel = {'status': 'UNRESOLVED (missing dev process)', 'missing': missing}
        (OUT / 'selection.json').write_text(json.dumps(sel, indent=1, sort_keys=True) + '\n')
        return sel
    raw = {c: done[c][1] for c in CELLS}
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / 'dev-raw.json.gz').write_bytes(gzip.compress(json.dumps(raw, sort_keys=True).encode(), mtime=0))
    sel, cover = select_depth(raw)
    if 'status' in sel:
        (OUT / 'selection.json').write_text(json.dumps(sel, indent=1, sort_keys=True) + '\n')
        return sel
    Rs, budget, included = sel['R_star'], sel['budget'], sel['included_cells']
    sel.update(dev_indices=[DEV.start, DEV.stop - 1],
               dev_sha256={c: digest(tasks('dev', DEV, [c])[c]) for c in CELLS},
               process_seconds={c: raw[c]['seconds'] for c in CELLS})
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
        jobs = [(c, Rs, j, budget[c]) for c in included]
        done, missing = bounded_map(_margin_cell, jobs, len(included))
        if missing:
            sel['status'] = 'UNRESOLVED (missing w_margin dev process)'
            (OUT / 'selection.json').write_text(json.dumps(sel, indent=1, sort_keys=True) + '\n')
            return sel
        wm_raw = dict(done[x] for x in jobs)
        wm = {k: float(np.mean([np.mean(wm_raw[c][k]) - base[c] for c in included])) for k in wm_raw[included[0]]}
        key = max(wm, key=lambda k: (wm[k], -float(k.split('/')[0]), -float(k.split('/')[1])))
        sel.update(w_max=float(key.split('/')[0]), m0=float(key.split('/')[1]), w_margin_gains=wm)
    (OUT / 'selection.json').write_text(json.dumps(sel, indent=1, sort_keys=True) + '\n')
    return sel


def _rec(r):
    return {'status': r.status, 'firings': r.firings, 'scored': r.scored, 'reason': r.reason}


def direct(task):
    """Exact checked evaluator outcome in search vocabulary (PROVED is verified by checked)."""
    status, _, _ = Index(task.snapshot).checked(task.query)
    return 'VERIFIED' if status == 'PROVED' else status


def test_rows(c, sel, ms, split_indices=TEST):
    """All primary/secondary rows of one cell, with scored/reason, plus direct outcomes."""
    Rs, j, w, b = sel['R_star'], sel['j'], sel['w'], sel['budget'][c]
    rows, direct_out = [], []
    data = tasks('test', split_indices, [c])[c]
    for i, (t, y) in enumerate(data):
        base = {'cell': c, 'index': i, 'expected': 'VERIFIED' if y else 'NONDERIVED'}
        for name, order in orders(t).items():
            rows.append({**base, 'route': name, **_rec(search(t.snapshot, t.query, order, budget=b))})
        for s, m in ms.items():
            L = logits(m, t)
            for R in DEPTHS:
                rows.append({**base, 'route': 'w0', 'seed': s, 'depth': R, **_rec(run_full(t, L[R - 1], b))})
            rows.append({**base, 'route': 'cd', 'seed': s, 'depth': Rs,
                         **_rec(run_full(t, contrast(L[Rs - 1], L[j - 1], w), b))})
            ww = w_margin(L[Rs - 1], sel['w_max'], sel['m0'])
            rows.append({**base, 'route': 'w_margin', 'seed': s, 'depth': Rs, 'w': ww,
                         **_rec(run_full(t, contrast(L[Rs - 1], L[j - 1], ww), b))})
        direct_out.append(direct(t))
    return data, rows, direct_out


def _test_cell(c):
    torch.set_num_threads(1)
    sel = json.loads((OUT / 'selection.json').read_text())
    Rs, j, w = sel['R_star'], sel['j'], sel['w']
    ms, timing, equiv, t0 = models(), [], [], time.perf_counter()
    data, rows, direct_out = test_rows(c, sel, ms)
    for i, (t, _) in enumerate(data[:100]):
        if i < 50:  # hidden/logit equivalence on seed 0
            L = logits(ms[0], t)
            hid = hidden_cd(ms[0], t, Rs, j, w)
            equiv.append(max(abs(p - q) for p, q in zip(hid, contrast(L[Rs - 1], L[j - 1], w))))
        a = time.perf_counter(); logits(ms[0], t); tm = time.perf_counter() - a  # secondary timing
        a = time.perf_counter(); Index(t.snapshot).checked(t.query); td = time.perf_counter() - a
        timing.append((tm, td))
    return c, {'rows': rows, 'direct': direct_out, 'timing': timing, 'hidden_logit_max_abs_diff': max(equiv),
               'sha256': digest(data), 'positives': sum(y for _, y in data),
               'shapes': [shape(t.snapshot, t.query) for t, _ in data], 'seconds': time.perf_counter() - t0}


def _replay_cell(c):
    """Frozen replay-1 of one cell: test rows with scored/reason and direct outcomes,
    plus the status of every unbounded dev run (the original archive kept firings only)."""
    torch.set_num_threads(1)
    sel = json.loads((OUT / 'selection.json').read_text())
    ms, t0 = models(), time.perf_counter()
    data, rows, direct_out = test_rows(c, sel, ms)
    dev = {}
    for i, t in [(i, t) for i, (t, y) in enumerate(tasks('dev', DEV, [c])[c]) if y]:
        for s, m in ms.items():
            L = logits(m, t)
            for R in DEPTHS:
                dev[f'{i}/{s}/{R}'] = run(t, L[R - 1], UNBOUNDED)
                for jj in JS:
                    if jj < R:
                        for ww in WS:
                            dev[f'{i}/{s}/{R}/{jj}/{ww}'] = run(t, contrast(L[R - 1], L[jj - 1], ww), UNBOUNDED)
    return c, {'rows': rows, 'direct': direct_out, 'dev': dev, 'sha256': digest(data),
               'seconds': time.perf_counter() - t0}


def cmd_replay():
    import subprocess
    sel = json.loads((OUT / 'selection.json').read_text())
    if REPLAY.exists():
        sys.exit(f'{REPLAY} exists; a replay is written once and never overwritten')
    done, missing = bounded_map(_replay_cell, sel['included_cells'], len(sel['included_cells']))
    REPLAY.mkdir(parents=True)
    rows = [r for c in sel['included_cells'] if c in done for r in done[c][1]['rows']]
    data = ''.join(json.dumps(r, sort_keys=True) + '\n' for r in rows).encode()
    (REPLAY / 'test-rows.jsonl.gz').write_bytes(gzip.compress(data, mtime=0))
    dev = {c: done[c][1]['dev'] for c in done}
    (REPLAY / 'dev-runs.json.gz').write_bytes(gzip.compress(json.dumps(dev, sort_keys=True).encode(), mtime=0))
    commit = subprocess.run(['git', 'rev-parse', 'HEAD'], capture_output=True, text=True,
                            cwd=OUT.parent.parent).stdout.strip()
    meta = {'replay_id': 'replay-1', 'code_commit': commit, 'torch': torch.__version__,
            'selection': sel, 'missing': missing,
            'direct': {c: done[c][1]['direct'] for c in done},
            'test_sha256': {c: done[c][1]['sha256'] for c in done},
            'process_seconds': {c: done[c][1]['seconds'] for c in done}}
    (REPLAY / 'meta.json').write_text(json.dumps(meta, indent=1, sort_keys=True) + '\n')


def cmd_test():
    sel = json.loads((OUT / 'selection.json').read_text())
    if 'j' not in sel:
        sys.exit('no testable configuration; primary comparison not run')
    done, missing = bounded_map(_test_cell, sel['included_cells'], len(sel['included_cells']))
    if missing:  # the decision's exact-key validation then reports UNRESOLVED
        (OUT / 'test-missing.json').write_text(json.dumps(missing, indent=1, sort_keys=True) + '\n')
    res = dict(done.values())
    wanted = {h for r in res.values() for h in r['shapes']}
    hit = {shape(g.snapshot, g.query) for cfg in TRAIN_GRID for k in range(64000)
           for g in [generate('train', k, cfg)]} & wanted
    rows = [row for c in sel['included_cells'] if c in res for row in res[c]['rows']]
    timing = [x for c in sel['included_cells'] if c in res for x in res[c]['timing']]
    meta = {'selection': sel,
            'test_sha256': {c: r['sha256'] for c, r in res.items()},
            'positives': {c: r['positives'] for c, r in res.items()},
            'process_seconds': {c: r['seconds'] for c, r in res.items()},
            'hidden_logit_max_abs_diff': {c: r['hidden_logit_max_abs_diff'] for c, r in res.items()},
            'direct': {c: r['direct'] for c, r in res.items()},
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
     'test': cmd_test, 'replay': cmd_replay}.get(cmd, lambda: sys.exit(__doc__))()
