"""Phase 6 Stage A (#55): shared-weight recurrent scorer, frozen manifest docs/phase6-stage-a.md.

The model is untrusted. It scores every rule once per query from the initial
snapshot; ``guided_search.search`` uses the scores only to order legal
candidates and the existing checker decides VERIFIED. PyTorch is needed only
here. Weights are stored as float32 ``.npz`` (no pickle).

    python -m logistream.experiments.stage_a_model train   # 5 seeds x 2 variants
    python -m logistream.experiments.stage_a_model dev     # selection on dev
    python -m logistream.experiments.stage_a_model test    # sealed test, after selection
"""
import gzip
import hashlib
import json
import platform
import random
import sys
import time
from pathlib import Path

import numpy as np
import torch
from torch import nn

from logistream.core.demand_core import Index
from logistream.core.guided_search import search
from logistream.core.proof_tasks import GENERATOR_VERSION, PREDICATES, generate, least_model
from logistream.experiments.stage_a_baselines import GRID, orders

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / 'results' / 'stage-a'
SEEDS = range(5)
VARIANTS = ('final', 'perdepth')
DEPTHS = (1, 2, 4, 8, 16)
R_TRAIN, STEPS, PER_CELL, TRAIN_INDICES, LR, D = 8, 2000, 5, 64000, 3e-3, 32
CELLS = 'ABCDEF'
BUDGET = dict(zip(CELLS, (4, 8, 24, 16, 48, 32)))  # = results/stage_a_baselines.json cell budgets (tested)
DEV_TASKS, TEST_TASKS = 200, 500


def features(task):
    """Label-free inputs: atom features, rule head index, padded body indices."""
    snap, q = task.snapshot, task.query
    atoms = sorted(set(snap.facts) | {q} | {h for h, _ in snap.rules}
                   | {a for _, b in snap.rules for a in b})
    index = {a: i for i, a in enumerate(atoms)}
    x = np.zeros((len(atoms), 10), np.float32)
    for i, a in enumerate(atoms):
        x[i, PREDICATES.index(a[0])] = 1
        x[i, 4] = a in snap.facts
        x[i, 5] = a == q
        x[i, 6:10] = (a[1] == q[1], a[1] == q[2], a[2] == q[1], a[2] == q[2])
    width = max(len(b) for _, b in snap.rules)
    head = np.array([index[h] for h, _ in snap.rules], np.int64)
    body = np.full((len(snap.rules), width), -1, np.int64)
    for r, (_, b) in enumerate(snap.rules):
        body[r, :len(b)] = [index[a] for a in b]
    return x, head, body


def target(task):
    """Training label only: rule in the query's backward slice and fully derivable."""
    snap = task.snapshot
    model = least_model(snap)
    relevant = set(Index(snap).slice(task.query)[1])
    return np.array([i in relevant and h in model and all(a in model for a in b)
                     for i, (h, b) in enumerate(snap.rules)], np.float32)


def batch(tasks, labels=True):
    xs, heads, bodies, ys, rule_task = [], [], [], [], []
    offset = 0
    width = max(max(len(b) for _, b in t.snapshot.rules) for t in tasks)
    for k, t in enumerate(tasks):
        x, h, b = features(t)
        pad = np.full((len(b), width), -1, np.int64)
        pad[:, :b.shape[1]] = np.where(b >= 0, b + offset, -1)
        xs.append(x); heads.append(h + offset); bodies.append(pad)
        rule_task.append(np.full(len(h), k))
        if labels:
            ys.append(target(t))
        offset += len(x)
    out = [torch.from_numpy(np.concatenate(v)) for v in (xs, heads, bodies)]
    out.append(torch.from_numpy(np.concatenate(ys)) if labels else None)
    out.append(torch.from_numpy(np.concatenate(rule_task)))
    return out


class Recurrent(nn.Module):
    def __init__(self):
        super().__init__()
        self.embed = nn.Linear(10, D)
        self.message = nn.Sequential(nn.Linear(3 * D, 64), nn.GELU(), nn.Linear(64, D))
        self.update = nn.Sequential(nn.Linear(3 * D, 64), nn.GELU(), nn.Linear(64, D))
        self.norm = nn.LayerNorm(D)
        self.head = nn.Linear(2 * D, 1)

    def rule_state(self, h, head, body):
        mask = (body >= 0).unsqueeze(-1)
        hb = h[body.clamp(min=0)]
        mean = (hb * mask).sum(1) / mask.sum(1)
        return h[head], mean, hb.masked_fill(~mask, -torch.inf).amax(1)

    def forward(self, x, head, body, depth):
        """Per-depth rule logits l_1..l_depth, one shared block applied depth times."""
        h = self.embed(x)
        mask = (body >= 0)
        logits = []
        for _ in range(depth):
            hh, mean, mx = self.rule_state(h, head, body)
            m = self.message(torch.cat((hh, mean, mx), -1))
            down = torch.zeros_like(h).index_add_(0, body[mask], m.repeat_interleave(mask.sum(1), 0))
            up = torch.zeros_like(h).index_add_(0, head, m)
            h = self.norm(h + self.update(torch.cat((h, down, up), -1)))
            hh, mean, _ = self.rule_state(h, head, body)
            logits.append(self.head(torch.cat((hh, mean), -1)).squeeze(-1))
        return logits


def stream(seed):
    rng = random.Random(f'stage-a-batch/{seed}')
    for _ in range(STEPS):
        yield [generate('train', rng.randrange(TRAIN_INDICES), c)
               for c in GRID for _ in range(PER_CELL)]


def weights_sha(model):
    h = hashlib.sha256()
    for k, v in model.state_dict().items():
        h.update(k.encode()); h.update(v.detach().cpu().numpy().astype('<f4').tobytes())
    return h.hexdigest()


def save(model, path):
    np.savez(path, **{k: v.detach().cpu().numpy().astype(np.float32) for k, v in model.state_dict().items()})


def load(path):
    model = Recurrent()
    with np.load(path, allow_pickle=False) as z:
        model.load_state_dict({k: torch.from_numpy(z[k]) for k in z.files})
    return model.eval()


def train(seed, variant, batches, device):
    torch.manual_seed(seed)
    model = Recurrent().to(device)
    opt = torch.optim.Adam(model.parameters(), lr=LR)
    loss_fn = nn.BCEWithLogitsLoss()
    start, log, head_calls = time.perf_counter(), [], 0
    for step, data in enumerate(batches):
        x, head, body, y, _ = (t.to(device) if t is not None else None for t in data)
        logits = model(x, head, body, R_TRAIN)
        used = logits if variant == 'perdepth' else logits[-1:]
        loss = sum(loss_fn(l, y) for l in used) / len(used)
        head_calls += len(used) * len(y)
        opt.zero_grad(); loss.backward(); opt.step()
        if step % 200 == 0 or step == STEPS - 1:
            log.append([step, float(loss.detach())])
    return model.cpu().eval(), {'loss': log, 'train_seconds': time.perf_counter() - start,
                                'train_head_calls': head_calls}


def cmd_train():
    torch.set_num_threads(1)
    device = 'cuda' if torch.cuda.is_available() else 'cpu'
    OUT.mkdir(parents=True, exist_ok=True)
    meta = {'generator': GENERATOR_VERSION, 'torch': torch.__version__, 'device': device,
            'python': platform.python_version(), 'params': sum(p.numel() for p in Recurrent().parameters()),
            'runs': []}
    for seed in SEEDS:
        tasks = list(stream(seed))
        digest = hashlib.sha256(''.join(t.fingerprint for b in tasks for t in b).encode()).hexdigest()
        batches = [batch(b) for b in tasks]
        for variant in VARIANTS:
            model, info = train(seed, variant, batches, device)
            save(model, OUT / f'{variant}-seed{seed}.npz')
            meta['runs'].append({'seed': seed, 'variant': variant, 'train_stream_sha256': digest,
                                 'weights_sha256': weights_sha(model), **info})
            print(seed, variant, info['loss'][-1], round(info['train_seconds'], 1), file=sys.stderr)
    (OUT / 'train.json').write_text(json.dumps(meta, indent=1, sort_keys=True) + '\n')


@torch.no_grad()
def scores(model, task, depths):
    x, head, body, _, _ = batch([task], labels=False)
    logits = model(x, head, body, max(depths))
    return {r: logits[r - 1].double().tolist() for r in depths}


def evaluate(split, n):
    """One row per (task, route). Model rows: every seed x variant x depth."""
    torch.set_num_threads(1)
    models = {(s, v): load(OUT / f'{v}-seed{s}.npz') for s in SEEDS for v in VARIANTS}
    rows = []
    for cell, config in zip(CELLS, GRID):
        b = BUDGET[cell]
        for i in range(n):
            t = generate(split, i, config)
            truth = 'VERIFIED' if t.query in least_model(t.snapshot) else 'NONDERIVED'
            base = {'cell': cell, 'index': i, 'expected': truth}

            def run(route, order, **kw):
                r = search(t.snapshot, t.query, order, budget=b)
                rows.append({**base, 'route': route, 'status': r.status, 'firings': r.firings,
                             'scored': r.scored, 'reason': r.reason, **kw})
            for name, order in orders(t).items():
                run(name, order)
            for (seed, variant), model in models.items():
                start = time.perf_counter()
                by_depth = scores(model, t, DEPTHS)
                seconds = time.perf_counter() - start
                for r, s in by_depth.items():
                    run('model', lambda st, ids, s=s: [s[k] for k in ids],
                        seed=seed, variant=variant, depth=r)
                rows[-1]['score_seconds_all_depths'] = seconds
    return rows


def summary(rows):
    acc = {}
    for row in rows:
        key = (row['route'], row.get('variant'), row.get('depth'), row.get('seed'), row['cell'])
        a = acc.setdefault(key, [0, 0, 0, 0])
        a[0] += row['status'] == row['expected']
        a[1] += 1
        a[2] += row['status'] != row['expected'] and row['status'] != 'UNKNOWN'
        a[3] += row['status'] == 'UNKNOWN'
    return [{'route': k[0], 'variant': k[1], 'depth': k[2], 'seed': k[3], 'cell': k[4],
             'accuracy': v[0] / v[1], 'n': v[1], 'wrong_decided': v[2], 'unknown': v[3]}
            for k, v in sorted(acc.items(), key=lambda kv: tuple(str(x) for x in kv[0]))]


def select(summ):
    """Manifest §4: highest seed-mean dev accuracy averaged over cells; ties -> smaller R, final."""
    means = {}
    for s in summ:
        if s['route'] == 'model':
            means.setdefault((s['variant'], s['depth']), []).append(s['accuracy'])
    score = {k: sum(v) / len(v) for k, v in means.items()}
    best = max(score, key=lambda k: (score[k], -k[1], k[0] == 'final'))
    return {'variant': best[0], 'depth': best[1], 'dev_mean_accuracy': score[best],
            'all': {f'{v}/R{r}': a for (v, r), a in sorted(score.items())}}


def cmd_eval(split, n):
    rows = evaluate(split, n)
    summ = summary(rows)
    out = {'split': split, 'tasks_per_cell': n, 'summary': summ}
    if split == 'dev':
        out['selection'] = select(summ)
    data = ''.join(json.dumps(r, sort_keys=True) + '\n' for r in rows).encode()
    (OUT / f'{split}-rows.jsonl.gz').write_bytes(gzip.compress(data, mtime=0))
    (OUT / f'{split}.json').write_text(json.dumps(out, indent=1, sort_keys=True) + '\n')
    return out


if __name__ == '__main__':
    cmd = sys.argv[1] if len(sys.argv) > 1 else ''
    if cmd == 'train':
        cmd_train()
    elif cmd == 'dev':
        print(json.dumps(cmd_eval('dev', DEV_TASKS)['selection'], indent=1))
    elif cmd == 'test':
        if not (OUT / 'selection.json').exists():
            sys.exit('commit results/stage-a/selection.json before generating test')
        cmd_eval('test', TEST_TASKS)
    else:
        sys.exit(__doc__)
