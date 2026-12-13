"""Phase 6 Stage D (#56 iterative deepening at the same firing budget), frozen manifest docs/phase6-stage-d.md.

    python -m logistream.experiments.stage_d dev    # section 5 selection, writes results/stage-d/selection.json
    python -m logistream.experiments.stage_d test   # only after results/stage-d/selection.json is committed

Reuses the Stage B weights (hash-checked) and the Stage C forward pass. For
every query the head logits l_1..l_16 of one continued pass are computed
once; the fixed route, the 26 DR and 26 DC schedules and the secondary
routes are then pure searches over those scores. Scores only order; the
checker accepts. One bounded process job per (cell, seed).
"""
import gzip
import itertools
import json
import sys
import time
from collections import Counter
from pathlib import Path

from logistream.core import adaptive_depth as AD
from logistream.core.demand_core import Index
from logistream.core.guided_search import search
from logistream.core.proof_tasks import generate, least_model, shape
from logistream.experiments.stage_a_baselines import GRID as STAGE_A_GRID, orders

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / 'results' / 'stage-d'
CAP = AD.CAP
SEEDS = range(20)
DEV = range(200, 400)
TEST = range(1000, 1500)
PRIMARY = ('G', 'H', 'I')
DEPTHS = (1, 2, 4, 8, 16)
SCHEDULES = tuple(s for m in range(2, len(DEPTHS) + 1) for s in itertools.combinations(DEPTHS, m))
ROUTES = ('DR', 'DC')
MIN_GAIN_PT = 1
TERMINAL = ('VERIFIED', 'NONDERIVED')


def key(s):
    return '-'.join(map(str, s))


def split(budget, m):
    """Section 3: q firings for each of the first m - 1 stages, the rest for the last."""
    if type(budget) is not int or type(m) is not int or m < 1 or budget < m:
        raise ValueError('need budget >= m >= 1')
    q = budget // m
    return [q] * (m - 1) + [budget - (m - 1) * q]


def table(scores):
    return lambda st, ids: [scores[k] for k in ids]


def fixed(task, L, budget, R=CAP):
    r = search(task.snapshot, task.query, table(L[R - 1]), budget=budget)
    return [r.status, r.firings]


def dr(task, L, sched, budget, cache=None):
    """Deepening with restart: [status, firings, deepest depth reached, stages run]."""
    total = 0
    for k, (R, b) in enumerate(zip(sched, split(budget, len(sched))), 1):
        ck = (R, b)
        if cache is not None and ck in cache:
            st, f = cache[ck]
        else:
            r = search(task.snapshot, task.query, table(L[R - 1]), budget=b)
            st, f = r.status, r.firings
            if cache is not None:
                cache[ck] = (st, f)
        total += f
        if st in TERMINAL:
            break
    return [st, total, R, k]


def dc(task, L, sched, budget):
    """Deepening with continuation: one search, scores switch at firings q, 2q, ..."""
    m = len(sched)
    q = split(budget, m)[0]
    reached = [1]

    def order(st, ids):
        k = min(m, 1 + st.step // q)
        reached[0] = max(reached[0], k)
        s = L[sched[k - 1] - 1]
        return [s[i] for i in ids]

    r = search(task.snapshot, task.query, order, budget=budget)
    k = reached[0]
    return [r.status, r.firings, sched[k - 1], k]


def deepening_full(task, L, budget):
    """Stage C secondary: full budget per stage, up to 5B firings."""
    total = 0
    for k, R in enumerate(DEPTHS, 1):
        st, f = fixed(task, L, budget, R)
        total += f
        if st in TERMINAL:
            break
    return [st, total, R, k]


def logits(model, task):
    from logistream.experiments import stage_c as C

    it = C.loops(model, task)
    hs, ls = zip(*(next(it) for _ in range(CAP)))
    return hs[0].shape[0], list(ls)


def evaluate(task, L, budget):
    cache = {}
    return {'fixed': fixed(task, L, budget),
            'fixed_R': {str(R): fixed(task, L, budget, R) for R in (1, 2, 4, 8)},
            'DR': {key(s): dr(task, L, s, budget, cache) for s in SCHEDULES},
            'DC': {key(s): dc(task, L, s, budget) for s in SCHEDULES},
            'deepening_full': deepening_full(task, L, budget),
            'fixed_5B': fixed(task, L, 5 * budget)}


def _run(args):
    import torch
    from logistream.experiments import stage_c as C

    split_name, cell, seed = args
    torch.set_num_threads(1)
    t0 = time.perf_counter()
    model, wsha = C.load_seed(seed)
    _, budget = C.cells()[cell]
    idx = DEV if split_name == 'dev' else TEST
    ts = [generate(split_name, i, C.cells()[cell][0]) for i in idx]
    rows, controls = [], []
    for i, t in zip(idx, ts):
        expected = 'VERIFIED' if t.query in least_model(t.snapshot) else 'NONDERIVED'
        a, L = logits(model, t)
        rows.append({'cell': cell, 'seed': seed, 'index': i, 'a': a, 'n': len(L[0]),
                     'expected': expected, **evaluate(t, L, budget)})
        if seed == 0:
            r = search(t.snapshot, t.query, orders(t)['slice'], budget=budget)
            a0 = time.perf_counter()
            st, _, _ = Index(t.snapshot).checked(t.query)
            controls.append({'cell': cell, 'index': i, 'expected': expected, 'slice': [r.status, r.firings],
                             'direct': 'VERIFIED' if st == 'PROVED' else st,
                             'direct_ms': (time.perf_counter() - a0) * 1e3})
    return {'rows': rows, 'controls': controls, 'weights_sha256': wsha, 'sha256': C.digest(ts),
            'shapes': [shape(t.snapshot, t.query) for t in ts] if seed == 0 else None,
            'seconds': time.perf_counter() - t0}


def run_split(split_name):
    from logistream.experiments import stage_b as B

    jobs = [(split_name, c, s) for c in PRIMARY for s in SEEDS]
    done, missing = B.bounded_map(_run, jobs, 4)
    name = lambda j: f'{j[1]}/{j[2]}'  # noqa: E731
    return {name(j): v for j, v in done.items()}, {name(j): v for j, v in missing.items()}


# ---- accounting (shared by selection and the NumPy-only decision) ----

def cost_fixed(row):
    return AD.cost_fixed(row['a'], row['n'], row['fixed'][1])


def cost_route(row, out):
    st, f, deepest, stages = out
    return AD.cost_deepening(row['a'], row['n'], deepest, stages, f)


def select(rows):
    """Section 5: per route, max dev accuracy gain among schedules with dev cost ratio < 1.0."""
    # Equal cell sizes make the cell mean exactly the pooled paired gain.
    counts = Counter(r['cell'] for r in rows)
    if set(counts) != set(PRIMARY) or len(set(counts.values())) != 1:
        raise ValueError('need balanced primary cells')
    fc = sum(cost_fixed(r) for r in rows)
    out = {}
    for route in ROUTES:
        cands, eligible = {}, []
        for s in SCHEDULES:
            k = key(s)
            gain = cost = 0
            for r in rows:
                o = r[route][k]
                gain += (o[0] == r['expected']) - (r['fixed'][0] == r['expected'])
                cost += cost_route(r, o)
            cands[k] = {'schedule': list(s), 'cost_ratio': cost / fc,
                        'accuracy_difference_pt': 100 * gain / len(rows)}
            if cost < fc:
                eligible.append((-gain, cost, len(s), s))
        best = None
        if eligible:
            neg_gain, _, _, chosen = min(eligible)
            best = cands[key(chosen)]
        if best is None:
            status = 'REFUTED (dev only): no schedule with dev cost ratio < 1.0'
        elif -100 * neg_gain <= MIN_GAIN_PT * len(rows):
            status = 'REFUTED (dev only): selected dev accuracy gain <= +1 pt'
        else:
            status = 'TEST'
        out[route] = {'candidates': cands, 'selected': best, 'status': status}
    return out


def write_once(path, data):
    if path.exists():
        sys.exit(f'{path} exists; Stage D archives are written once')
    path.write_bytes(data)


def refuse_existing(*names):
    for n in names:
        if (OUT / n).exists():
            sys.exit(f'{OUT / n} exists; Stage D archives are written once')


def gz_json(obj):
    return gzip.compress(json.dumps(obj, separators=(',', ':')).encode(), mtime=0)


def cmd_dev():
    from logistream.experiments import stage_c as C

    OUT.mkdir(parents=True, exist_ok=True)
    refuse_existing('dev-rows.json.gz', 'selection.json')
    res, missing = run_split('dev')
    if missing:
        sys.exit(f'missing dev processes: {sorted(missing)}')
    C.check_dev_hashes(res)
    rows = [r for k in sorted(res) for r in res[k]['rows']]
    sel = select(rows)
    out = {'routes': sel, 'dev_indices': [DEV.start, DEV.stop - 1],
           'dev_sha256': {c: res[f'{c}/0']['sha256'] for c in PRIMARY},
           'weights_sha256': {k: v['weights_sha256'] for k, v in res.items()},
           'process_seconds': {k: v['seconds'] for k, v in res.items()},
           'status': 'TEST' if any(v['status'] == 'TEST' for v in sel.values()) else 'REFUTED (dev only)'}
    write_once(OUT / 'dev-rows.json.gz', gz_json(rows))
    write_once(OUT / 'selection.json', (json.dumps(out, indent=1, sort_keys=True) + '\n').encode())
    return out


def leakage(shapes_by_cell):
    """Shape collisions with Stage A train 0..63,999 (Stage A configs, as Stage C) and earlier tests 0..999."""
    from logistream.experiments import stage_a_model as A, stage_c as C

    wanted = {h for v in shapes_by_cell.values() for h in v}
    train = {h for cfg in STAGE_A_GRID for k in range(A.TRAIN_INDICES)
             for g in [generate('train', k, cfg)] for h in [shape(g.snapshot, g.query)] if h in wanted}
    out = {}
    for c, v in shapes_by_cell.items():
        cfg, _ = C.cells()[c]
        earlier = {shape(g.snapshot, g.query) for g in (generate('test', k, cfg) for k in range(1000))}
        out[c] = {'train': [i for i, h in zip(TEST, v) if h in train],
                  'earlier_test': [i for i, h in zip(TEST, v) if h in earlier]}
    return out


def cmd_test():
    import torch
    from logistream.experiments import stage_c as C

    sel_path = OUT / 'selection.json'
    sel = json.loads(sel_path.read_text())
    if sel.get('status') != 'TEST':
        sys.exit(f'no test: {sel.get("status")}')
    if not C.committed(sel_path):
        sys.exit('commit results/stage-d/selection.json before generating test')
    refuse_existing('test-rows.json.gz', 'test-controls.json.gz', 'test-meta.json')
    res, missing = run_split('test')
    rows = [r for k in sorted(res) for r in res[k]['rows']]
    controls = [r for k in sorted(res) for r in res[k]['controls']]
    shapes = {c: res[f'{c}/0']['shapes'] for c in PRIMARY if f'{c}/0' in res}
    meta = {'selection': sel, 'missing': missing, 'test_indices': [TEST.start, TEST.stop - 1],
            'test_sha256': {k: v['sha256'] for k, v in res.items()},
            'weights_sha256': {k: v['weights_sha256'] for k, v in res.items()},
            'process_seconds': {k: v['seconds'] for k, v in res.items()},
            'leakage': leakage(shapes), 'torch': torch.__version__}
    write_once(OUT / 'test-rows.json.gz', gz_json(rows))
    write_once(OUT / 'test-controls.json.gz', gz_json(controls))
    write_once(OUT / 'test-meta.json', (json.dumps(meta, indent=1, sort_keys=True) + '\n').encode())


if __name__ == '__main__':
    cmd = sys.argv[1] if len(sys.argv) > 1 else ''
    {'dev': lambda: print(json.dumps({r: {k: v for k, v in x.items() if k != 'candidates'}
                                      for r, x in cmd_dev()['routes'].items()}, indent=1)),
     'test': cmd_test}.get(cmd, lambda: sys.exit(__doc__))()
