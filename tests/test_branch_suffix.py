from dataclasses import replace
from itertools import product
from random import Random
import unittest

from logistream.experiments.branch_suffix import BranchAudit, BranchRows, RepeatedForkRows, RepeatedForkAudit
from logistream.experiments.reachability_audit import verify_batch
from logistream.experiments.reachability_shortcuts import RowFirst
from logistream.experiments.versioned_rows import SparseSupports


class BranchTests(unittest.TestCase):
    def test_exhaustive_graphs(self):
        for n in (3, 4):
            pairs = list(product(range(n), repeat=2))
            edges = [(x, y) for x, y in pairs if n == 3 or x != y]
            for mask in range(1 << len(edges)):
                ref, m = SparseSupports(), BranchRows(8192)
                for i, (x, y) in enumerate(edges):
                    if mask & (1 << i):
                        for engine in (ref, m):
                            engine.update(i, (False, x, y))
                for q in pairs:
                    self.assertEqual(m.ask(*q), ref.ask(*q), (n, mask, q))

    def test_tie_order_and_retraction(self):
        m = BranchRows(8192)
        for i, (x, y) in enumerate(((0, 2), (0, 1), (1, 3), (2, 3))):
            m.update(i, (False, x, y))
        m.update(4, (True, 0, 3))
        m.update(5, (True, 1, 3))
        a = m.ask(0, 3)
        first = next(iter(m.out[0]))
        self.assertEqual(a.path, (2, 3) if first == 1 else (1, 4))
        self.assertEqual(a.objection, 5)
        m.update(first+1, None)
        b = m.ask(0, 3)
        self.assertTrue(b.path)
        self.assertNotEqual(a.path, b.path)
        m.update(4-first, None)
        self.assertEqual(m.ask(0, 3).path, ())

    def test_shorter_second_branch_and_stale_candidate(self):
        m, audit = RowFirst(), BranchAudit(8192)
        for i, (x, y) in enumerate(((0, 1), (0, 2), (1, 3), (3, 4), (2, 4))):
            m.update(i, (False, x, y))
        q = 0, 4
        old = m.ask(*q)
        self.assertTrue(audit.advance(bytes(32), m.history, m.tip))
        self.assertTrue(audit.verify(m.tip, [(q, old)]))
        self.assertFalse(audit.verify(m.tip, [(q, replace(old, path=(1, 3, 4)))]))
        m.update(4, None)
        self.assertTrue(audit.advance(old.tip, m.history[-1:], m.tip))
        self.assertFalse(audit.verify(m.tip, [(q, replace(old, tip=m.tip))]))
        self.assertTrue(audit.verify(m.tip, [(q, replace(old, tip=m.tip, path=(1, 3, 4)))]))

    def test_random_updates_and_caps(self):
        rng = Random(914)
        m = RowFirst()
        audits = [cls(b) for cls in (BranchAudit, RepeatedForkAudit) for b in (0, 450, 8192)]
        for _ in range(160):
            base, lo = m.tip, len(m.history)
            for _ in range(3):
                fact = None if rng.randrange(6) == 0 else (
                    rng.randrange(5) == 0, rng.randrange(8), rng.randrange(8))
                m.update(rng.randrange(25), fact)
            claims = [(q, m.ask(*q)) for q in product(range(8), repeat=2)]
            self.assertTrue(verify_batch(m.history, m.tip, claims))
            for audit in audits:
                self.assertTrue(audit.advance(base, m.history[lo:], m.tip))
                self.assertTrue(audit.verify(m.tip, claims))
                self.assertLessEqual(audit._reference.peak, audit._reference.budget)

    def test_distinct_roots_and_oversize(self):
        for budget in (0, 8192):
            m = RepeatedForkRows(budget)
            for i, (x, y) in enumerate(((0, 2), (0, 3), (1, 3), (1, 2), (2, 4))):
                m.update(i, (False, x, y))
            for _ in range(2):
                self.assertEqual(m.ask(0, 4).path, (1, 5))
            self.assertEqual(m.forks, 0)
            self.assertEqual(m.ask(1, 4).path, (4, 5))
            self.assertEqual(m.forks, 1)
            m.update(4, (False, 3, 4))
            self.assertEqual(m.ask(0, 4).path, (2, 6))
            self.assertEqual(m.forks, 2 if budget else 1)
