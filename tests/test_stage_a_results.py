"""Replay checks for the saved Stage A archives (NumPy only; torch part optional)."""
import gzip
import importlib.util
import json
import unittest
from pathlib import Path

from logistream.core.guided_search import search
from logistream.core.proof_tasks import generate, least_model
from logistream.experiments.stage_a_baselines import GRID, orders
from reproduction.stage_a_gate import gate, load

OUT = Path(__file__).resolve().parents[1] / 'results' / 'stage-a'
BUDGET = dict(zip('ABCDEF', (4, 8, 24, 16, 48, 32)))


class TestStageAResults(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.rows = load('test')
        cls.selection = json.loads((OUT / 'selection.json').read_text())

    def test_budget_constants_match_frozen_baselines(self):
        saved = json.loads((OUT.parent / 'stage_a_baselines.json').read_text())
        self.assertEqual([c['budget'] for c in saved['cells']], [BUDGET[c] for c in 'ABCDEF'])

    def test_gate_recomputes(self):
        saved = json.loads((OUT / 'gate.json').read_text())
        again = json.loads(json.dumps(gate(self.rows, self.selection)))
        self.assertEqual(again, saved)
        self.assertEqual(saved['gate'], 'PASS')

    def test_selection_matches_dev(self):
        dev = json.loads((OUT / 'dev.json').read_text())['selection']
        self.assertEqual((dev['variant'], dev['depth']),
                         (self.selection['variant'], self.selection['depth']))

    def test_rows_complete_and_baselines_replay(self):
        by = {}
        for r in self.rows:
            by.setdefault((r['cell'], r['index']), []).append(r)
        self.assertEqual(len(by), 6 * 500)
        self.assertTrue(all(len(v) == 4 + 5 * 2 * 5 for v in by.values()))
        for cell, cfg in zip('ABCDEF', GRID):
            for i in range(0, 500, 25):
                t = generate('test', i, cfg)
                truth = 'VERIFIED' if t.query in least_model(t.snapshot) else 'NONDERIVED'
                for r in by[cell, i]:
                    self.assertEqual(r['expected'], truth)
                    if r['route'] != 'model':
                        x = search(t.snapshot, t.query, orders(t)[r['route']], budget=BUDGET[cell])
                        self.assertEqual((x.status, x.firings), (r['status'], r['firings']))

    def test_diagnostics_recompute(self):
        from reproduction.stage_a_diagnostics import label_order, routes
        saved = json.loads((OUT / 'diagnostics.json').read_text())
        table, union = routes(self.rows, self.selection)
        self.assertEqual(json.loads(json.dumps(table)), saved['routes'])
        self.assertEqual(json.loads(json.dumps(union)), saved['union_of_routes_accuracy'])
        from reproduction.stage_a_diagnostics import union_all
        self.assertEqual(union_all(self.rows), saved['union_all_archived_accuracy'])
        self.assertEqual(label_order(), saved['label_order_accuracy'])

    @unittest.skipUnless(importlib.util.find_spec('torch'), 'optional PyTorch pilot')
    def test_model_rows_replay_from_saved_weights(self):
        import torch
        from logistream.experiments import stage_a_model as m
        torch.set_num_threads(1)
        v, depth = self.selection['variant'], self.selection['depth']
        want = {(r['cell'], r['index'], r['seed']): r for r in self.rows
                if r['route'] == 'model' and r['variant'] == v and r['depth'] == depth}
        for seed in m.SEEDS:
            model = m.load(OUT / f'{v}-seed{seed}.npz')
            for cell, cfg in zip('ABCDEF', GRID):
                for i in range(0, 500, 50):
                    t = generate('test', i, cfg)
                    s = m.scores(model, t, (depth,))[depth]
                    x = search(t.snapshot, t.query, lambda st, ids: [s[k] for k in ids], budget=BUDGET[cell])
                    r = want[cell, i, seed]
                    self.assertEqual((x.status, x.firings), (r['status'], r['firings']))


if __name__ == '__main__':
    unittest.main()
