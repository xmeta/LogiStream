"""Stage D harness and decision checks (#56, docs/phase6-stage-d.md section 7)."""
import gzip
import importlib.util
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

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


def row(cell='G', seed=0, index=1000, hit=True):
    o = ['VERIFIED', 1] if hit else ['UNKNOWN', 1]
    r = {'cell': cell, 'seed': seed, 'index': index, 'a': 3, 'n': 2, 'expected': 'VERIFIED',
         'fixed': ['UNKNOWN', 1], 'fixed_5B': list(o), 'deepening_full': [o[0], 1, 1, 1],
         'fixed_R': {R: ['UNKNOWN', 1] for R in ('1', '2', '4', '8')}}
    for route in D.ROUTES:
        r[route] = {s: [o[0], 1, D.schedule(s)[0], 1] for s in D.SCHEDULES}
    return r


class TestValidate(unittest.TestCase):
    budgets = {'G': 8, 'H': 16, 'I': 16}

    def full(self):
        return [row(c, s, i) for c in D.PRIMARY for s in range(D.SEEDS) for i in range(D.START, D.START + D.N)]

    def rejects(self, mutate):
        rows = self.full()
        mutate(rows)
        with self.assertRaises((ValueError, KeyError)):
            D.validate(rows, self.budgets, D.SCHEDULES)

    def test_complete_passes(self):
        D.validate(self.full(), self.budgets, D.SCHEDULES)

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

    def test_deepest_must_match_schedule(self):
        self.rejects(lambda rs: rs[0]['DR'].update({'1-16': ['VERIFIED', 1, 16, 1]}))

    def test_bad_fixed_R(self):
        self.rejects(lambda rs: rs[0]['fixed_R'].pop('8'))

    def test_bad_status(self):
        self.rejects(lambda rs: rs[0].update(fixed=['PROVED', 1]))

    def test_missing_schedule(self):
        self.rejects(lambda rs: rs[0]['DC'].pop('1-16'))

    def test_stages_exceed_depth(self):
        self.rejects(lambda rs: rs[0]['DC'].update({'1-16': ['VERIFIED', 1, 16, 3]}))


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


class TestDecideEndToEnd(unittest.TestCase):
    """Synthetic complete archive in a temporary results/stage-d; DR always proves, fixed never does."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        out = Path(self.tmp.name)
        root = D.ROOT / 'results' / 'stage-b'
        stage_b = json.loads((root / 'selection.json').read_text())
        runs = json.loads((root / 'train.json').read_text())['runs']
        w = {f'{c}/{r["seed"]}': r['weights_sha256'] for c in D.PRIMARY for r in runs}
        sel = {'status': 'TEST', 'dev_sha256': {c: stage_b['dev_sha256'][c] for c in D.PRIMARY},
               'weights_sha256': w,
               'routes': {'DR': {'status': 'TEST', 'selected': {'schedule': [1, 16]}},
                          'DC': {'status': 'REFUTED (dev only): selected dev accuracy gain <= +1 pt',
                                 'selected': {'schedule': [1, 16]}}}}
        rows = [row(c, s, i) for c in D.PRIMARY for s in range(D.SEEDS) for i in range(D.START, D.START + D.N)]
        controls = [{'cell': c, 'index': i, 'expected': 'VERIFIED', 'slice': ['UNKNOWN', 1], 'direct': 'VERIFIED',
                     'direct_ms': 0.1} for c in D.PRIMARY for i in range(D.START, D.START + D.N)]
        meta = {'selection': sel, 'missing': {}, 'weights_sha256': w,
                'test_sha256': {k: 'a' * 64 for k in w}, 'leakage': {c: {'train': [], 'earlier_test': []}
                                                               for c in D.PRIMARY}}
        (out / 'selection.json').write_text(json.dumps(sel))
        (out / 'test-meta.json').write_text(json.dumps(meta))
        (out / 'test-rows.json.gz').write_bytes(gzip.compress(json.dumps(rows).encode()))
        (out / 'test-controls.json.gz').write_bytes(gzip.compress(json.dumps(controls).encode()))
        self.out, self.sel, self.meta = out, sel, meta
        patcher = mock.patch.object(D, 'OUT', out)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.addCleanup(self.tmp.cleanup)

    def test_supported_path(self):
        with mock.patch.object(D, 'REPS', 50):
            res = D.decide()
        self.assertEqual(res['routes']['DR']['status'], 'SUPPORTED')
        self.assertEqual(res['routes']['DR']['accuracy_difference_pt'], 100.0)
        self.assertTrue(res['routes']['DC']['status'].startswith('REFUTED (dev only)'))
        self.assertEqual(res['status'], 'SUPPORTED')
        self.assertEqual(res['cells']['G']['DR_stage_of_success'], {'1': 10000, '2': 0, '3': 0, '4': 0, '5': 0})

    def test_selection_mismatch_invalid(self):
        changed = dict(self.sel, routes=dict(self.sel['routes'], DR={'status': 'TEST', 'selected': {'schedule': [2, 4]}}))
        (self.out / 'selection.json').write_text(json.dumps(changed))
        res = D.decide()
        self.assertIn('differs from committed selection.json', res['status'])

    def test_dev_hash_mismatch_invalid(self):
        bad = dict(self.sel, dev_sha256={'G': 'x', 'H': 'y', 'I': 'z'})
        (self.out / 'selection.json').write_text(json.dumps(bad))
        (self.out / 'test-meta.json').write_text(json.dumps(dict(self.meta, selection=bad)))
        self.assertIn('dev hash mismatch', D.decide()['status'])

    def test_both_refuted_on_dev(self):
        sel = dict(self.sel, status='REFUTED (dev only)', routes={
            'DR': {'status': 'REFUTED (dev only): no schedule with dev cost ratio < 1.0', 'selected': None},
            'DC': self.sel['routes']['DC']})
        (self.out / 'selection.json').write_text(json.dumps(sel))
        self.assertEqual(D.decide()['status'], 'REFUTED (dev only)')

    def test_modes_and_hashes_fail_closed(self):
        routes = self.sel['routes']
        invalid = 'UNRESOLVED (invalid:'
        for change in ({'status': 'OTHER'}, {'status': 'REFUTED (dev only)'},
                       {'routes': {'DC': routes['DC']}}, {'routes': dict(routes, DR=routes['DC'])},
                       {'routes': dict(routes, DC=dict(routes['DC'], status='REFUTED nonsense'))}):
            bad = dict(self.sel, **change)
            (self.out / 'selection.json').write_text(json.dumps(bad))
            (self.out / 'test-meta.json').write_text(json.dumps(dict(self.meta, selection=bad)))
            self.assertTrue(D.decide()['status'].startswith(invalid), change)
        (self.out / 'selection.json').write_text(json.dumps(self.sel))
        hashes = self.meta['test_sha256']
        for grid in ({}, {k: v for k, v in hashes.items() if not k.startswith('I/')},
                     {**hashes, 'I/19': 'b' * 64}, {**hashes, 'I/20': 'a' * 64},
                     {k: 'x' for k in hashes}, {k: None for k in hashes}):
            (self.out / 'test-meta.json').write_text(json.dumps(dict(self.meta, test_sha256=grid)))
            self.assertTrue(D.decide()['status'].startswith(invalid))

    def test_duplicate_json_key_invalid(self):
        (self.out / 'test-meta.json').write_text('{"missing": {}, "missing": {}}')
        with self.assertRaises(ValueError):
            D.decide()


class TestSelectAndCost(unittest.TestCase):
    def test_exact_dev_gain_and_ranking(self):
        from logistream.experiments import stage_d as S
        rows = []
        for c, n, equal in zip(D.PRIMARY, (8, 70, 42), (40, 40, 40)):
            for i in range(max(n, equal) + 1):
                r = row(c, hit=False)
                for route in D.ROUTES:
                    if i < n or (route == 'DC' and c == 'I' and i == n):
                        r[route]['1-4'][0] = 'VERIFIED'
                    if i < equal:
                        r[route]['1-2'][0] = 'VERIFIED'
                rows.append(r)
            rows.extend([row(c, hit=False)] * (4000 - max(n, equal) - 1))
        result = S.select(rows)
        self.assertEqual(result['DR']['candidates']['1-4']['accuracy_difference_pt'], 1.0)
        self.assertEqual(result['DR']['selected']['schedule'], [1, 2])
        self.assertTrue(result['DR']['status'].startswith('REFUTED (dev only)'))
        self.assertEqual(result['DC']['selected']['schedule'], [1, 4])
        self.assertEqual(result['DC']['status'], 'TEST')

    def test_exact_bootstrap_boundary(self):
        import numpy as np
        hits = np.zeros((3, 20, 500))
        for cell, n in zip(hits, (3, 175, 122)):
            cell.flat[:n] = 1
        z = {'fh': np.zeros_like(hits), 'DRh': hits, 'DRc': np.ones_like(hits),
             'fc': np.full_like(hits, 2)}
        with mock.patch.object(D, 'REPS', 1), mock.patch.object(np.random, 'default_rng') as rng:
            rng.return_value.integers.side_effect = [np.arange(20), np.tile(np.arange(500), (3, 1))]
            acc, cost = D.bootstrap(z, {'DR': '1-2'})['DR']
        self.assertEqual(acc, [1.0, 1.0])
        self.assertEqual(D.route_status(acc, cost), 'REFUTED')

    def test_select_rules(self):
        from logistream.core import adaptive_depth as AD
        from logistream.experiments import stage_d as S
        good = {D.schedule(k): ['VERIFIED', 1, D.schedule(k)[0], 1] for k in D.SCHEDULES}
        rows = []
        for c in D.PRIMARY:
            r = {'cell': c, 'a': 3, 'n': 2, 'expected': 'VERIFIED', 'fixed': ['UNKNOWN', 8]}
            for route in D.ROUTES:
                r[route] = {S.key(s): list(good[s]) for s in S.SCHEDULES}
            rows.append(r)
        sel = S.select(rows)
        for route in D.ROUTES:
            # every schedule gains 100 pt; tie on accuracy -> lowest cost = first depth 1, fewest stages, (1, 2)
            self.assertEqual(sel[route]['selected']['schedule'], [1, 2])
            self.assertEqual(sel[route]['status'], 'TEST')
            self.assertAlmostEqual(sel[route]['candidates']['1-2']['cost_ratio'],
                                   AD.cost_deepening(3, 2, 1, 1, 1) / AD.cost_fixed(3, 2, 8))
        for r in rows:  # no gain anywhere -> dev refutation at the +1 pt boundary
            r['fixed'] = ['VERIFIED', 1]
        self.assertTrue(S.select(rows)['DR']['status'].startswith('REFUTED (dev only): selected dev accuracy'))
        for r in rows:  # every schedule as costly as fixed -> no admissible schedule
            for route in D.ROUTES:
                for k in r[route]:
                    r[route][k] = ['VERIFIED', 1, 16, 1]
            r['fixed'] = ['UNKNOWN', 1]
        self.assertTrue(S.select(rows)['DC']['status'].startswith('REFUTED (dev only): no schedule'))

    def test_cost_accounting_hand_sized(self):
        from logistream.core import adaptive_depth as AD
        from logistream.experiments import stage_d as S
        row_ = {'a': 4, 'n': 3, 'fixed': ['VERIFIED', 5]}
        self.assertEqual(S.cost_fixed(row_), 320 * 4 + 16 * 8192 * 7 + 64 * 3 + 5)
        self.assertEqual(S.cost_route(row_, ['VERIFIED', 6, 4, 3]), 320 * 4 + 4 * 8192 * 7 + 3 * 64 * 3 + 6)
        self.assertEqual(AD.cost_deepening(4, 3, 4, 3, 6), S.cost_route(row_, ['UNKNOWN', 6, 4, 3]))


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
        """Distinct score tables per depth reveal which depth ordered each firing."""
        S = self.S
        checked = 0
        for t, L, b in self.cases:
            if b == 16:
                checked += self._switch(S, t, L, b)
        self.assertGreater(checked, 0)

    def _switch(self, S, t, L, b):
        marked = [[float(R * 1000 + k) for k in range(len(L[0]))] for R in range(1, 17)]
        used = []

        def spy(snap, query, order, budget):
            def wrapped(st, ids):
                out = order(st, ids)
                used.append((st.step, round(out[0] // 1000)))
                return out
            return S_search(snap, query, wrapped, budget=budget)

        S_search, S.search = S.search, spy
        try:
            st, f, deepest, stages = S.dc(t, marked, (1, 4, 16), b)
        finally:
            S.search = S_search
        if not used:  # no scored choice (e.g. single candidates); nothing to check
            return 0
        # B = 16, m = 3: q = 5; firings 0..4 use depth 1, 5..9 depth 4, 10.. depth 16
        for step, R in used:
            self.assertEqual(R, 1 if step < 5 else 4 if step < 10 else 16)
        last = max(s for s, _ in used)
        self.assertEqual(stages, 1 if last < 5 else 2 if last < 10 else 3)
        self.assertEqual(deepest, (1, 4, 16)[stages - 1])
        self.assertLessEqual(f, b)
        return 1


if __name__ == '__main__':
    unittest.main()
