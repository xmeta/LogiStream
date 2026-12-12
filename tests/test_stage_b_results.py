"""Replay checks for the saved Stage B archives (NumPy only; torch part optional)."""
import gzip
import importlib.util
import json
import unittest
from pathlib import Path

import numpy as np

from logistream.core.guided_search import search
from logistream.core.proof_tasks import Config, generate, least_model
from logistream.experiments.stage_a_baselines import orders

OUT = Path(__file__).resolve().parents[1] / 'results' / 'stage-b'
CELLS = {'G': Config(depth=8, branch=1, distractors=4, constants=20),
         'H': Config(depth=6, branch=2, distractors=3, constants=24),
         'I': Config(depth=10, branch=1, distractors=6, constants=24)}
DEPTHS, BUDGETS = (1, 2, 4, 8, 16), (8, 12, 16, 24, 32, 48, 64, 96, 128, 192, 256)


class TestStageBResults(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.sel = json.loads((OUT / 'selection.json').read_text())
        cls.raw = json.loads(gzip.decompress((OUT / 'dev-raw.json.gz').read_bytes()))

    def test_selection_recomputes_independently(self):
        raw, sel = self.raw, self.sel
        pos = {c: raw[c]['positives'] for c in CELLS}
        for c in CELLS:  # positives are exactly the oracle-positive dev tasks 200..399
            want = [k for k, i in enumerate(range(200, 400))
                    if generate('dev', i, CELLS[c]).query in least_model(generate('dev', i, CELLS[c]).snapshot)]
            self.assertEqual(pos[c], want)
        fire = {R: np.mean([np.mean([raw[c]['w0'][f'{i}/{s}/{R}'] for i in pos[c] for s in range(20)])
                            for c in CELLS]) for R in DEPTHS}
        Rs = sorted(DEPTHS, key=lambda R: (fire[R], R))[0]
        self.assertEqual(Rs, sel['R_star'])
        cov = lambda c, table, key, b: np.mean([np.mean([raw[c][table][f'{i}/{s}/' + key] <= b for i in pos[c]])
                                                for s in range(20)])
        for c in CELLS:
            ok = [b for b in BUDGETS if 0.5 <= cov(c, 'w0', str(Rs), b) <= 0.95]
            self.assertEqual(ok[0] if ok else None, sel['budget'][c])
        inc = sel['included_cells']
        gains = {(j, w): np.mean([cov(c, 'cd', f'{Rs}/{j}/{w}', sel['budget'][c]) -
                                  cov(c, 'w0', str(Rs), sel['budget'][c]) for c in inc])
                 for j in (1, 2, 4, 8) if j < Rs for w in (0.25, 0.5, 1, 2)}
        best = max(gains.values())
        ties = sorted((w, -j) for (j, w), g in gains.items() if g == best)
        self.assertEqual((sel['w'], sel['j']), (ties[0][0], -ties[0][1]))

    @unittest.skipUnless((OUT / 'decision.json').exists(), 'test split not yet evaluated')
    def test_decision_recomputes(self):
        from reproduction.stage_b_decision import decide, load
        meta = json.loads((OUT / 'test-meta.json').read_text())
        rows = load()
        saved = json.loads((OUT / 'decision.json').read_text())
        self.assertEqual(json.loads(json.dumps(decide(rows, meta))), saved)
        self.assertEqual(saved['wrong_decided_all_rows'], 0)
        for r in rows[::997]:  # sampled baseline rows replay exactly
            if r['route'] in ('fifo', 'random', 'overlap', 'slice'):
                t = generate('test', r['index'], CELLS[r['cell']])
                x = search(t.snapshot, t.query, orders(t)[r['route']], budget=self.sel['budget'][r['cell']])
                self.assertEqual((x.status, x.firings), (r['status'], r['firings']))

    @unittest.skipUnless(importlib.util.find_spec('torch') and (OUT / 'decision.json').exists(),
                         'optional PyTorch pilot')
    def test_model_rows_replay(self):
        import torch
        from logistream.core.contrastive_guidance import contrast
        from logistream.experiments import stage_b as B
        from reproduction.stage_b_decision import load
        torch.set_num_threads(1)
        sel, rows = self.sel, load()
        want = {(r['cell'], r['index'], r['seed'], r['route'], r.get('depth')): r for r in rows if 'seed' in r}
        ms = {s: B.A.load(OUT / f'perdepth-seed{s}.npz') for s in (0, 7, 19)}
        for c in sel['included_cells']:
            for i in range(0, 500, 100):
                t = generate('test', i, CELLS[c])
                for s, m in ms.items():
                    L = B.logits(m, t)
                    got = B.run(t, contrast(L[sel['R_star'] - 1], L[sel['j'] - 1], sel['w']), sel['budget'][c])
                    r = want[c, i, s, 'cd', sel['R_star']]
                    self.assertEqual(got, (r['status'], r['firings']))

    @unittest.skipUnless(importlib.util.find_spec('torch'), 'optional PyTorch pilot')
    def test_budget_prefix_for_model_orders(self):
        # stage_b dev derives coverage at budget b from one unbounded run.
        import torch
        from logistream.core.contrastive_guidance import contrast
        from logistream.experiments import stage_b as B
        torch.set_num_threads(1)
        m = B.A.load(OUT / 'perdepth-seed3.npz')
        for c, cfg in CELLS.items():
            for i in range(200, 215):
                t = generate('dev', i, cfg)
                L = B.logits(m, t)
                for s in (L[15], contrast(L[15], L[1], 0.5), L[3]):
                    st, f = B.run(t, s, 10**9)
                    self.assertEqual(B.run(t, s, f)[0], st)
                    if f > 0:
                        self.assertEqual(B.run(t, s, f - 1)[0], 'UNKNOWN')


if __name__ == '__main__':
    unittest.main()
