"""Stage D harness and decision checks (#56, docs/phase6-stage-d.md section 7)."""
import importlib.util
import unittest

from reproduction import stage_d_decision as D

HAS_TORCH = importlib.util.find_spec('torch') is not None


class TestDecisionRule(unittest.TestCase):
    def test_route_status_branches(self):
        self.assertEqual(D.route_status([1.5, 4.0], [0.5, 0.99]), 'SUPPORTED')
        self.assertEqual(D.route_status([1.0, 4.0], [0.5, 0.9]), 'UNRESOLVED')  # LB not > +1
        self.assertEqual(D.route_status([1.5, 4.0], [0.5, 1.0]), 'UNRESOLVED')  # UB not < 1.0
        self.assertEqual(D.route_status([-2.0, 1.0], [0.5, 0.9]), 'REFUTED')  # UB <= +1
        self.assertEqual(D.route_status([2.0, 5.0], [1.0, 1.2]), 'REFUTED')  # cost LB >= 1.0

    def test_overall(self):
        dev = 'REFUTED (dev only): selected dev accuracy gain <= +1 pt'
        self.assertEqual(D.overall({'DR': 'SUPPORTED', 'DC': 'REFUTED'}), 'SUPPORTED')
        self.assertEqual(D.overall({'DR': dev, 'DC': 'REFUTED'}), 'REFUTED')
        self.assertEqual(D.overall({'DR': dev, 'DC': 'UNRESOLVED'}), 'UNRESOLVED')
        self.assertTrue(D.overall({'DR': 'SUPPORTED'}, wrong=1).startswith('UNRESOLVED (invalid'))

    def test_direct_unknown_is_wrong(self):
        ok = {'expected': 'VERIFIED', 'slice': ['UNKNOWN', 8], 'direct': 'VERIFIED'}
        self.assertFalse(D.control_wrong(ok))
        self.assertTrue(D.control_wrong({**ok, 'direct': 'UNKNOWN'}))


def row(cell='G', seed=0, index=1000, sched=('1-16',)):
    r = {'cell': cell, 'seed': seed, 'index': index, 'a': 3, 'n': 2, 'expected': 'VERIFIED',
         'fixed': ['VERIFIED', 1], 'fixed_5B': ['VERIFIED', 1], 'deepening_full': ['VERIFIED', 1, 1, 1],
         'fixed_R': {'1': ['UNKNOWN', 8]}}
    for route in D.ROUTES:
        r[route] = {s: ['VERIFIED', 1, 16, 2] for s in sched}
    return r


class TestValidate(unittest.TestCase):
    budgets = {'G': 8, 'H': 16, 'I': 16}

    def full(self):
        return [row(c, s, i) for c in D.PRIMARY for s in range(D.SEEDS) for i in range(D.START, D.START + D.N)]

    def rejects(self, mutate):
        rows = self.full()
        mutate(rows)
        with self.assertRaises((ValueError, KeyError)):
            D.validate(rows, self.budgets, ['1-16'])

    def test_complete_passes(self):
        D.validate(self.full(), self.budgets, ['1-16'])

    def test_missing(self):
        self.rejects(lambda rs: rs.pop())

    def test_duplicate(self):
        self.rejects(lambda rs: rs.__setitem__(1, dict(rs[0])))

    def test_out_of_range_index(self):
        self.rejects(lambda rs: rs[0].update(index=999))

    def test_bool_seed(self):
        self.rejects(lambda rs: rs[0].update(seed=False))

    def test_firings_over_budget(self):
        self.rejects(lambda rs: rs[0].update(fixed=['VERIFIED', 9]))

    def test_route_over_budget(self):
        self.rejects(lambda rs: rs[0]['DR'].update({'1-16': ['VERIFIED', 9, 16, 2]}))

    def test_bad_status(self):
        self.rejects(lambda rs: rs[0].update(fixed=['PROVED', 1]))

    def test_missing_schedule(self):
        self.rejects(lambda rs: rs[0]['DC'].pop('1-16'))

    def test_stages_exceed_depth(self):
        self.rejects(lambda rs: rs[0]['DC'].update({'1-16': ['VERIFIED', 1, 2, 3]}))


class TestEvidence(unittest.TestCase):
    runs = [{'seed': s, 'weights_sha256': f'{s:064x}'} for s in range(D.SEEDS)]

    def meta(self):
        w = {f'{c}/{s}': f'{s:064x}' for c in D.PRIMARY for s in range(D.SEEDS)}
        return {'weights_sha256': dict(w), 'selection': {'weights_sha256': dict(w)}}

    def test_weights(self):
        D.validate_weights(self.meta(), self.runs)
        m = self.meta()
        m['weights_sha256'].pop('I/19')
        with self.assertRaises(ValueError):
            D.validate_weights(m, self.runs)
        m = self.meta()
        m['selection']['weights_sha256']['G/0'] = '0' * 63 + '9'
        with self.assertRaises(ValueError):
            D.validate_weights(m, self.runs)
        with self.assertRaises(ValueError):
            D.validate_weights(self.meta(), self.runs + [self.runs[0]])

    def controls(self):
        return [{'cell': c, 'index': i, 'expected': 'VERIFIED', 'slice': ['UNKNOWN', 8], 'direct': 'VERIFIED',
                 'direct_ms': 0.1} for c in D.PRIMARY for i in range(D.START, D.START + D.N)]

    def test_controls(self):
        b = {'G': 8, 'H': 16, 'I': 16}
        self.assertEqual(len(D.validate_controls(self.controls(), b)), 3 * D.N)
        for mutate in (lambda xs: xs.pop(), lambda xs: xs.append(dict(xs[0])),
                       lambda xs: xs[0].update(direct_ms=float('nan')), lambda xs: xs[0].update(slice=['UNKNOWN', 9])):
            xs = self.controls()
            mutate(xs)
            with self.assertRaises(ValueError):
                D.validate_controls(xs, b)


@unittest.skipUnless(HAS_TORCH, 'optional PyTorch pilot')
class TestHarness(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import torch
        from logistream.experiments import stage_c as C
        from logistream.experiments import stage_d as S
        from logistream.core.proof_tasks import generate
        torch.set_num_threads(1)
        cls.S, cls.C = S, C
        m, _ = C.load_seed(1)
        cls.cases = []
        for cell in ('G', 'I'):
            cfg, b = C.cells()[cell]
            for i in (200, 201, 202, 203):
                t = generate('dev', i, cfg)
                cls.cases.append((t, S.logits(m, t)[1], b))

    def test_schedules_and_split(self):
        S = self.S
        self.assertEqual(len(S.SCHEDULES), 26)
        self.assertEqual(len(set(S.SCHEDULES)), 26)
        for b in (8, 16):
            for m in range(1, 6):
                parts = S.split(b, m)
                self.assertEqual(sum(parts), b)
                self.assertTrue(all(p >= 1 for p in parts))
        with self.assertRaises(ValueError):
            S.split(3, 5)

    def test_dr_single_stage_equals_fixed_and_truncation(self):
        S = self.S
        for t, L, b in self.cases:
            self.assertEqual(S.dr(t, L, (16,), b), [*S.fixed(t, L, b), 16, 1])
            for R in (1, 4, 16):
                st, f = S.fixed(t, L, b, R)
                for small in range(1, b + 1):
                    got = S.fixed(t, L, small, R)
                    want = [st, f] if st in S.TERMINAL and f <= small else ['UNKNOWN', small]
                    self.assertEqual(got, want)

    def test_dr_budget_and_stop(self):
        S = self.S
        for t, L, b in self.cases:
            for s in S.SCHEDULES:
                st, f, deepest, stages = S.dr(t, L, s, b)
                self.assertLessEqual(f, b)
                self.assertIn(deepest, s)
                self.assertEqual(deepest, s[stages - 1])
                if st == 'UNKNOWN':
                    self.assertEqual(stages, len(s))

    def test_dc_identical_scores_equals_single_search(self):
        S = self.S
        for t, L, b in self.cases:
            same = [L[15]] * 16
            for s in S.SCHEDULES:
                st, f, _, _ = S.dc(t, same, s, b)
                self.assertEqual([st, f], S.fixed(t, L, b))

    def test_dc_switch_points_and_charges(self):
        from logistream.core import guided_search as G
        S = self.S
        t, L, b = self.cases[-1]
        seen = []
        real = G.search

        def spy(snap, query, order, budget):
            def wrapped(st, ids):
                seen.append(st.step)
                return order(st, ids)
            return real(snap, query, wrapped, budget=budget)

        S.search, saved = spy, S.search
        try:
            sched = (1, 4, 16)
            st, f, deepest, stages = S.dc(t, L, sched, b)
        finally:
            S.search = saved
        q = S.split(b, 3)[0]
        self.assertLessEqual(f, b)
        want = max(min(3, 1 + x // q) for x in seen) if seen else 1
        self.assertEqual(stages, want)
        self.assertEqual(deepest, sched[stages - 1])


if __name__ == '__main__':
    unittest.main()
