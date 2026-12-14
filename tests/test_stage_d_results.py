"""Recompute the saved Stage D selection and decision from the dev rows (no torch)."""
import gzip
import json
import unittest
from pathlib import Path

OUT = Path(__file__).resolve().parents[1] / 'results' / 'stage-d'


class TestStageDResults(unittest.TestCase):
    def setUp(self):
        for name in ('selection.json', 'decision.json', 'dev-rows.json.gz'):
            self.assertTrue((OUT / name).is_file(), f'Missing Stage D result: {name}')

    def test_selection_recomputes(self):
        from logistream.experiments import stage_d as S
        rows = json.loads(gzip.decompress((OUT / 'dev-rows.json.gz').read_bytes()))
        saved = json.loads((OUT / 'selection.json').read_text())
        self.assertEqual(len(rows), 3 * 20 * 200)
        self.assertEqual(json.loads(json.dumps(S.select(rows))), saved['routes'])
        self.assertEqual(saved['status'], 'REFUTED (dev only)')
        hashes = saved['weights_sha256']
        self.assertIsInstance(hashes, dict)
        self.assertEqual(set(hashes), {f'{c}/{s}' for c in 'GHI' for s in range(20)})
        for key, digest in hashes.items():
            with self.subTest(weight=key):
                self.assertIsInstance(digest, str)
                self.assertRegex(digest, r'\A[0-9a-fA-F]{64}\Z')

    def test_decision_recomputes(self):
        from reproduction.stage_d_decision import decide
        saved = json.loads((OUT / 'decision.json').read_text())
        self.assertEqual(json.loads(json.dumps(decide())), saved)
        self.assertFalse((OUT / 'test-rows.json.gz').exists())


if __name__ == '__main__':
    unittest.main()
