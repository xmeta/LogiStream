"""Recompute the saved Stage C selection and decision (NumPy only)."""
import gzip
import json
import unittest
from pathlib import Path

import numpy as np

from logistream.core import adaptive_depth as AD

OUT = Path(__file__).resolve().parents[1] / 'results' / 'stage-c'
GRID = (0.003, 0.01, 0.03, 0.1, 0.15, 0.2, 0.3)


@unittest.skipUnless((OUT / 'selection.json').exists(), 'Stage C not yet run')
class TestStageCResults(unittest.TestCase):
    def test_selection_recomputes_independently(self):
        rows = json.loads(gzip.decompress((OUT / 'dev-rows.json.gz').read_bytes()))
        sel = json.loads((OUT / 'selection.json').read_text())
        self.assertEqual(len(rows), 3 * 20 * 200)
        traces = [[tuple(x) for x in r['trace']] for r in rows]
        fixed = sum(AD.cost_fixed(r['a'], r['n'], r['out'][-1][1]) for r in rows)
        best = None
        for td in GRID:
            for tc in GRID:
                acc, cost = {}, 0
                for r, tr in zip(rows, traces):
                    k = AD.stop_from_trace(tr, td, tc)
                    acc.setdefault(r['cell'], []).append(
                        (r['out'][k - 1][0] == r['expected']) - (r['out'][-1][0] == r['expected']))
                    cost += AD.cost_adaptive(r['a'], r['n'], k, r['out'][k - 1][1])
                d = np.mean([np.mean(v) for v in acc.values()]) * 100
                saved = sel['pairs'][f'{td}/{tc}']
                self.assertAlmostEqual(saved['cost_ratio'], cost / fixed, places=12)
                self.assertAlmostEqual(saved['accuracy_difference_pt'], d, places=9)
                if d >= -0.5 and (best is None or (cost / fixed, td, tc) < best):
                    best = (cost / fixed, td, tc)
        self.assertEqual((sel['selected']['tau_d'], sel['selected']['tau_c']), best[1:])
        self.assertEqual(sel['status'], 'TEST' if best[0] < 0.90 else sel['status'])

    @unittest.skipUnless((OUT / 'decision.json').exists(), 'test split not yet evaluated')
    def test_decision_recomputes(self):
        from reproduction.stage_c_decision import decide
        saved = json.loads((OUT / 'decision.json').read_text())
        self.assertEqual(json.loads(json.dumps(decide())), saved)
        self.assertEqual(saved['wrong_decided_all'], 0)
        p = saved['primary']
        lo, hi = p['cost_ratio_ci95']
        alo, ahi = p['accuracy_difference_ci95_pt']
        want = ('SUPPORTED' if hi < 0.9 and alo > -1 else 'REFUTED' if lo >= 0.9 or ahi < -1 else 'UNRESOLVED')
        self.assertEqual(saved['status'], want)


if __name__ == '__main__':
    unittest.main()
