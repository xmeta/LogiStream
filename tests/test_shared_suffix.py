from dataclasses import replace
from itertools import product
from random import Random
import unittest

from logistream.experiments.reachability_audit import verify_batch
from logistream.experiments.reachability_shortcuts import RowFirst
from logistream.experiments.shared_suffix import SuffixAudit, SuffixRows
from logistream.experiments.versioned_rows import SparseSupports


class SuffixTests(unittest.TestCase):
    def test_all_three_vertex_graphs(self):
        pairs = list(product(range(3), repeat=2))
        for mask in range(1 << len(pairs)):
            ref, m = SparseSupports(), SuffixRows(8192)
            for i, (x, y) in enumerate(pairs):
                if mask & (1 << i):
                    for engine in (ref, m):
                        engine.update(i, (False, x, y))
            for q in pairs:
                self.assertEqual(m.ask(*q), ref.ask(*q), (mask, q))

    def test_cross_root_reuse_and_dependencies(self):
        m = SuffixRows(8192)
        for slot, fact in enumerate([(False, 0, 2), (False, 1, 2), (False, 2, 3),
                                     (True, 0, 3), (False, 0, 2), (True, 2, 3)]):
            m.update(slot, fact)
        a = m.ask(0, 3)
        self.assertEqual((a.path, a.objection), ((1, 3), 4))
        b = m.ask(1, 3)
        self.assertEqual((b.path, b.objection), ((2, 3), None))
        self.assertEqual(m.builds, 1)
        m.update(0, None)
        self.assertEqual(m.ask(0, 3).path, (5, 3))
        self.assertEqual(m.builds, 1)
        m.update(2, None)
        self.assertFalse(m.ask(0, 3).path)
        self.assertFalse(m.ask(1, 3).path)
        self.assertEqual(m.builds, 2)
        m.update(2, (False, 2, 3))
        self.assertEqual(m.ask(1, 3).path, (2, 9))
        m.update(7, (False, 1, 3))
        self.assertEqual(m.ask(1, 3).path, (10,))
        m.update(7, None)
        self.assertEqual(m.ask(1, 3).path, (2, 9))

    def test_budget_and_canonical_replay(self):
        rng = Random(388)
        m = RowFirst()
        audits = [SuffixAudit(n) for n in (0, 450, 8192)]
        for _ in range(160):
            base, start = m.tip, len(m.history)
            for _ in range(rng.randint(1, 3)):
                fact = None if rng.randrange(4) == 0 else (
                    rng.randrange(4) == 0, rng.randrange(7), rng.randrange(7))
                m.update(rng.randrange(22), fact)
            claims = [(q, m.ask(*q)) for q in product(range(7), repeat=2)]
            self.assertTrue(verify_batch(m.history, m.tip, claims))
            q, a = rng.choice(claims)
            for audit in audits:
                self.assertTrue(audit.advance(base, m.history[start:], m.tip))
                self.assertTrue(audit.verify(m.tip, claims))
                self.assertFalse(audit.verify(base, claims))
                self.assertFalse(audit.verify(m.tip, [(q, replace(a, path=a.path+(0,)))]))
                self.assertLessEqual(audit._reference.peak, audit._reference.budget)

    def test_no_shortcut_at_branch_and_no_partial_proof(self):
        for share, fused in ((False, False), (True, False), (True, True)):
            m = SuffixRows(8192, share=share, fused=fused)
            m.update(0, (False, 0, 1))
            m.update(1, (False, 0, 2))
            m.update(2, (False, 2, 3))
            self.assertEqual(m.ask(0, 3).path, (2, 3))
            self.assertEqual(m.delegated, 0)
            m.update(1, None)
            self.assertEqual(m.ask(0, 3).path, ())
            self.assertEqual(m.ask(0, 1).path, (1,))
            self.assertEqual(m.delegated, int(share))
