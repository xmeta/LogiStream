"""Stage C harness checks (#56). Route accounting is NumPy-only but imports stage_c, which needs torch."""
import importlib.util
import math
import unittest

HAS_TORCH = importlib.util.find_spec('torch') is not None


def row(cell, expected, out, trace, a=3, n=2):
    return {'cell': cell, 'seed': 0, 'index': 0, 'a': a, 'n': n, 'expected': expected, 'trace': trace, 'out': out}


@unittest.skipUnless(HAS_TORCH, 'optional PyTorch pilot')
class TestStageC(unittest.TestCase):
    def test_loops_match_model_forward_and_lazy_rule(self):
        import torch
        from logistream.core import adaptive_depth as AD
        from logistream.core.proof_tasks import generate
        from logistream.experiments import stage_a_model as A
        from logistream.experiments import stage_c as C
        torch.set_num_threads(1)
        m, _ = C.load_seed(3)
        cfg, _ = C.cells()['G']
        for i in (200, 201, 202):
            t = generate('dev', i, cfg)
            x, head, body, _, _ = A.batch([t], labels=False)
            with torch.no_grad():
                ref = [l.double().tolist() for l in m(x, head, body, 16)]
            a, L, trace = C.trace_all(m, t)
            self.assertEqual(L, ref)
            self.assertEqual(a, x.shape[0])
            for td, tc in ((0.003, 0.003), (0.1, 0.1), (0.3, 0.3)):
                r, l, lazy = AD.adaptive(C.loops(m, t), td, tc)
                self.assertEqual(r, AD.stop_from_trace(trace, td, tc))
                self.assertEqual(l, L[r - 1])
                self.assertEqual(lazy, trace[:len(lazy)])

    def test_weights_hash_is_enforced(self):
        from logistream.experiments import stage_c as C
        _, sha = C.load_seed(0)
        self.assertEqual(len(sha), 64)

    def test_route_accounting(self):
        from logistream.core import adaptive_depth as AD
        from logistream.experiments import stage_c as C
        out = [['UNKNOWN', 8]] * 3 + [['VERIFIED', 5]] * 13
        trace = [(1.0, 1.0)] * 3 + [(0.0, 0.0)] * 12  # converges at r = 5
        r = row('G', 'VERIFIED', out, trace)
        self.assertEqual(C.fixed_route(r), ('VERIFIED', AD.cost_fixed(3, 2, 5)))
        self.assertEqual(C.adaptive_route(r, 0.1, 0.1), ('VERIFIED', AD.cost_adaptive(3, 2, 5, 5), 5))
        self.assertEqual(C.adaptive_route(r, -1, -1)[2], 16)
        # deepening: R=1,2 UNKNOWN (8 + 8), R=4 VERIFIED (5): loops 4, heads 3
        self.assertEqual(C.deepening_route(r), ('VERIFIED', AD.cost_deepening(3, 2, 4, 3, 21)))
        neg = row('G', 'NONDERIVED', [['NONDERIVED', 0]] * 16, trace)
        self.assertEqual(C.deepening_route(neg), ('NONDERIVED', AD.cost_deepening(3, 2, 1, 1, 0)))

    def test_calibration_branches(self):
        from logistream.experiments import stage_c as C
        fast = [(0.0, 0.0)] * 15
        good = [row(c, 'VERIFIED', [['VERIFIED', 1]] * 16, fast) for c in C.PRIMARY]
        sel = C.calibrate(good)
        self.assertEqual(len(sel['pairs']), 49)
        self.assertEqual(sel['status'], 'TEST')
        self.assertEqual((sel['selected']['tau_d'], sel['selected']['tau_c']), (0.003, 0.003))
        never = [row(c, 'VERIFIED', [['VERIFIED', 1]] * 16, [(1.0, 1.0)] * 15) for c in C.PRIMARY]
        self.assertTrue(C.calibrate(never)['status'].startswith('REFUTED (dev only): selected'))
        early_fail = [row(c, 'VERIFIED', [['UNKNOWN', 1]] * 15 + [['VERIFIED', 1]], fast) for c in C.PRIMARY]
        self.assertTrue(C.calibrate(early_fail)['status'].startswith('REFUTED (dev only): no admissible'))
        self.assertTrue(math.isfinite(C.calibrate(good)['selected']['cost_ratio']))


if __name__ == '__main__':
    unittest.main()
