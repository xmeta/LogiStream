"""Branch tests for reproduction/stage_c_decision.py (NumPy only, synthetic rows)."""
import json
import unittest
from pathlib import Path
from unittest.mock import patch

from reproduction import stage_c_decision as D

ROOT = Path(__file__).resolve().parents[1]


def row(cell='G', seed=0, index=500, out=None):
    return {'cell': cell, 'seed': seed, 'index': index, 'a': 3, 'n': 2, 'expected': 'VERIFIED',
            'out': out or [['VERIFIED', 1]] * 16, 'trace': [[1.0, 1.0]] * 15}


class TestStatusRule(unittest.TestCase):
    def test_supported(self):
        self.assertEqual(D.status_of([0.70, 0.89], [-0.9, 0.5], 0), 'SUPPORTED')

    def test_refuted_by_cost(self):
        self.assertEqual(D.status_of([0.90, 0.95], [-0.5, 0.5], 0), 'REFUTED')

    def test_refuted_by_accuracy(self):
        self.assertEqual(D.status_of([0.70, 0.80], [-3.0, -1.01], 0), 'REFUTED')

    def test_unresolved_boundaries(self):
        self.assertEqual(D.status_of([0.70, 0.90], [-0.5, 0.5], 0), 'UNRESOLVED')  # UB not < 0.90
        self.assertEqual(D.status_of([0.70, 0.80], [-1.0, 0.5], 0), 'UNRESOLVED')  # LB not > -1
        self.assertEqual(D.status_of([0.77, 0.84], [-1.09, 0.54], 0), 'UNRESOLVED')  # recorded result

    def test_wrong_outcome_invalidates(self):
        self.assertTrue(D.status_of([0.70, 0.80], [-0.5, 0.5], 1).startswith('UNRESOLVED (invalid'))

    def test_direct_unknown_counts_as_wrong(self):
        ok = {'expected': 'VERIFIED', 'slice': ['UNKNOWN', 8], 'direct': 'VERIFIED'}
        self.assertFalse(D.control_wrong(ok))
        self.assertTrue(D.control_wrong({**ok, 'direct': 'UNKNOWN'}))
        self.assertTrue(D.control_wrong({**ok, 'slice': ['NONDERIVED', 0]}))


class TestValidate(unittest.TestCase):
    def full(self):
        return [row(seed=s, index=i) for s in range(D.SEEDS) for i in range(D.START, D.START + D.N)]

    def test_complete_archive_passes(self):
        D.validate(self.full(), ('G',), {'G': 8})

    def rejects(self, mutate):
        rows = self.full()
        mutate(rows)
        with self.assertRaises(ValueError):
            D.validate(rows, ('G',), {'G': 8})

    def test_missing_row(self):
        self.rejects(lambda rs: rs.pop())

    def test_duplicate_row(self):
        self.rejects(lambda rs: rs.__setitem__(1, dict(rs[0])))

    def test_index_out_of_range(self):
        self.rejects(lambda rs: rs[0].update(index=499))

    def test_bool_seed(self):
        self.rejects(lambda rs: rs[0].update(seed=False))

    def test_firings_over_budget(self):
        self.rejects(lambda rs: rs[0].update(out=[['VERIFIED', 9]] * 16))

    def test_bad_status(self):
        self.rejects(lambda rs: rs[0].update(out=[['PROVED', 1]] * 16))

    def test_short_trace(self):
        self.rejects(lambda rs: rs[0].update(trace=[[1.0, 1.0]] * 14))

    def test_unknown_cell(self):
        self.rejects(lambda rs: rs[0].update(cell='Z'))


class TestFrozenCoverage(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.meta = json.loads((D.OUT / 'test-meta.json').read_text())
        cls.train = json.loads((D.OUT.parent / 'stage-b' / 'train.json').read_text())['runs']
        cls.controls = D.load('test-controls.json.gz')

    def test_reject_control_omission_even_at_fixed_count(self):
        rows = self.controls
        a, b = [next(i for i, x in enumerate(rows) if (x['cell'], x['index']) == ('H', n))
                for n in (502, 507)]
        for bad in (rows[:a] + rows[a+1:], rows[:a] + [rows[b]] + rows[a+1:],
                    rows + [rows[0]], rows[:a] + [dict(rows[a], index=502.0)] + rows[a+1:],
                    rows[:a] + [dict(rows[a], cell='A')] + rows[a+1:]):
            with patch.object(D, 'load', side_effect=[bad]), patch.object(D, 'bootstrap') as bootstrap:
                self.assertTrue(D.decide()['status'].startswith('UNRESOLVED (invalid:'))
                bootstrap.assert_not_called()

    def test_control_label_must_agree_with_model(self):
        c = self.controls[0]
        opposite = 'NONDERIVED' if c['expected'] == 'VERIFIED' else 'VERIFIED'
        with patch.object(D, 'load', side_effect=[self.controls, [dict(c, expected=opposite)]]):
            self.assertIn('control and model labels disagree', D.decide()['status'])

    def test_require_exact_process_hashes_before_loading_rows(self):
        expected = self.meta['weights_sha256']
        partial = {k: v for k, v in expected.items() if k != 'H/0'}
        self.assertEqual(len(expected), 180)
        read = Path.read_text
        for hashes in (None, {}, partial, {**partial, 'H/00': expected['H/0']},
                       {**expected, 'Z/0': expected['H/0']}, {**expected, 'A/1': 'x'},
                       {**expected, 'I/19': expected['I/18']}):
            meta = dict(self.meta, weights_sha256=hashes)
            if hashes is None:
                del meta['weights_sha256']
            def read_meta(path):
                return json.dumps(meta) if path == D.OUT / 'test-meta.json' else read(path)
            with patch.object(Path, 'read_text', read_meta), patch.object(D, 'load') as load:
                self.assertTrue(D.decide()['status'].startswith('UNRESOLVED (invalid:'))
                load.assert_not_called()

    def test_training_reference_is_complete_and_well_formed(self):
        D.validate_weights(self.meta, self.train)
        for bad in (self.train[:-1], self.train[1:] + [self.train[-1]],
                    [dict(self.train[0], seed=False)] + self.train[1:],
                    [dict(self.train[0], weights_sha256='z' * 64)] + self.train[1:]):
            with self.assertRaises(ValueError):
                D.validate_weights(self.meta, bad)
        with self.assertRaises(ValueError):
            D.validate_weights(dict(self.meta, selection={'weights_sha256': {}}), self.train)
        with self.assertRaises(ValueError):
            json.loads('{"H/0":"a","H/0":"b"}', object_pairs_hook=D.unique_keys)


class TestConstants(unittest.TestCase):
    def test_shift_budgets_match_stage_a(self):
        saved = json.loads((ROOT / 'results' / 'stage_a_baselines.json').read_text())
        self.assertEqual([D.SHIFT_BUDGETS[c] for c in D.SHIFT], [c['budget'] for c in saved['cells']])


if __name__ == '__main__':
    unittest.main()
