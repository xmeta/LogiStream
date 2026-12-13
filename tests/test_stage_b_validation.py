"""Regression tests for strict Stage B archive validation (PR #66 follow-up). NumPy only."""
import copy
import importlib.util
import json
import unittest
from pathlib import Path

from reproduction.stage_b_decision import N, SEEDS, decide, validate

OUT = Path(__file__).resolve().parents[1] / 'results' / 'stage-b'
SEL = {'included_cells': ['G'], 'R_star': 16, 'budget': {'G': 8}}


def archive():
    rows = []
    for i in range(N):
        e = 'VERIFIED' if i % 2 else 'NONDERIVED'
        base = {'cell': 'G', 'index': i, 'expected': e, 'status': 'UNKNOWN', 'firings': 8}
        rows += [{**base, 'route': b} for b in ('fifo', 'random', 'overlap', 'slice')]
        for s in range(SEEDS):
            rows += [{**base, 'route': 'w0', 'seed': s, 'depth': R} for R in (1, 2, 4, 8, 16)]
            rows += [{**base, 'route': r, 'seed': s, 'depth': 16} for r in ('cd', 'w_margin')]
    return rows


class TestValidate(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.rows = archive()

    def rows_with(self, k, **change):
        rows = copy.copy(self.rows)
        rows[k] = {**rows[k], **change}
        return rows

    def find(self, **want):
        return next(k for k, r in enumerate(self.rows) if all(r.get(a) == b for a, b in want.items()))

    def test_complete_archive_passes(self):
        validate(self.rows, SEL)

    def test_negative_index_does_not_alias(self):
        # The original count-only check accepted index -1 in place of 0 (aliasing 499).
        k = self.find(route='cd', seed=0, index=0)
        with self.assertRaisesRegex(ValueError, 'bad index'):
            validate(self.rows_with(k, index=-1), SEL)

    def test_bool_and_float_keys_rejected(self):
        k = self.find(route='cd', seed=1, index=1)
        for bad in (True, 1.0):
            with self.assertRaises(ValueError):
                validate(self.rows_with(k, index=bad), SEL)
            with self.assertRaises(ValueError):
                validate(self.rows_with(k, seed=bad), SEL)

    def test_duplicate_and_missing(self):
        with self.assertRaisesRegex(ValueError, 'duplicate'):
            validate(self.rows + [self.rows[0]], SEL)
        with self.assertRaisesRegex(ValueError, 'missing'):
            validate(self.rows[1:], SEL)

    def test_missing_seed_is_unresolved(self):
        rows = [r for r in self.rows if r.get('seed') != 19]
        meta = {'selection': SEL}
        self.assertTrue(decide(rows, meta)['status'].startswith('UNRESOLVED (invalid archive'))

    def test_route_depth_and_values(self):
        k = self.find(route='w0', seed=0, index=0, depth=4)
        for change, msg in (({'depth': 3}, 'depth'), ({'route': 'cd'}, 'depth'), ({'route': 'x'}, 'route'),
                            ({'status': 'PROVED'}, 'status'), ({'firings': 9}, 'firings'),
                            ({'firings': -1}, 'firings'), ({'expected': 'UNKNOWN'}, 'expected'),
                            ({'cell': 'H'}, 'cell')):
            with self.assertRaisesRegex(ValueError, msg):
                validate(self.rows_with(k, **change), SEL)
        b = self.find(route='slice', index=0)
        with self.assertRaisesRegex(ValueError, 'seed/depth'):
            validate(self.rows_with(b, seed=0), SEL)

    def test_labels(self):
        k = self.find(route='cd', seed=0, index=2)
        with self.assertRaisesRegex(ValueError, 'inconsistent'):
            validate(self.rows_with(k, expected='VERIFIED'), SEL)
        labels = {'G': ['VERIFIED' if i % 2 else 'NONDERIVED' for i in range(N)]}
        validate(self.rows, SEL, labels)
        labels['G'][0] = 'VERIFIED'
        with self.assertRaisesRegex(ValueError, 'oracle'):
            validate(self.rows, SEL, labels)


@unittest.skipUnless((OUT / 'audit.json').exists(), 'audit not yet run')
class TestAudit(unittest.TestCase):
    def test_audit_recomputes(self):
        from reproduction.stage_b_audit import audit
        got = json.loads(json.dumps(audit()))
        saved = json.loads((OUT / 'audit.json').read_text())
        self.assertEqual(got, saved)
        self.assertTrue(all(saved['validation'].values()))
        self.assertEqual(saved['replay']['rows_differing_from_original'], 0)
        self.assertFalse(saved['replay']['missing_processes'])
        for c in saved['replay']['dev'].values():
            self.assertTrue(c['same_keys'])
            self.assertEqual((c['not_verified'], c['firings_mismatch']), (0, 0))
        for c in saved['direct'].values():
            self.assertEqual(c['wrong_decided'], 0)


def _sleep(x):
    import time
    time.sleep(x)
    return x


@unittest.skipUnless(importlib.util.find_spec('torch'), 'optional PyTorch pilot')
class TestBoundedMap(unittest.TestCase):
    def test_timeout_and_error_are_recorded(self):
        from logistream.experiments import stage_b as B
        old = B.CEILING
        # Spawn workers import PyTorch before even the zero-second job can return.
        import multiprocessing
        B.CEILING = 10 if multiprocessing.get_start_method() == 'spawn' else 1
        slow = 3 * B.CEILING
        try:
            done, missing = B.bounded_map(_sleep, [0, 'x', slow], 3)
        finally:
            B.CEILING = old
        self.assertEqual(done, {0: 0})
        self.assertEqual(missing[slow], 'timeout')
        self.assertTrue(missing['x'].startswith('error'))


@unittest.skipUnless(importlib.util.find_spec('torch'), 'optional PyTorch pilot')
class TestDevSelection(unittest.TestCase):
    def test_select_depth_reproduces_archive_and_rejects_unverified(self):
        import gzip
        from logistream.experiments import stage_b as B
        raw = json.loads(gzip.decompress((OUT / 'dev-raw.json.gz').read_bytes()))
        saved = json.loads((OUT / 'selection.json').read_text())
        sel, cover = B.select_depth(raw)
        self.assertNotIn('status', sel)
        for k in ('R_star', 'budget', 'included_cells', 'mean_positive_firings_by_R', 'positives'):
            self.assertEqual(sel[k], saved[k])
        key = next(iter(raw['G']['w0']))
        raw['G']['w0'][key] = None  # an unbounded run that did not reach VERIFIED
        sel, cover = B.select_depth(raw)
        self.assertEqual(sel['status'], 'UNRESOLVED (unbounded dev run not VERIFIED)')
        self.assertIsNone(cover)
        self.assertFalse(B._hit(None, 10**9))


if __name__ == '__main__':
    unittest.main()
