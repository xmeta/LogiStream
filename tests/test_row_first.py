from dataclasses import replace
from random import Random
import unittest

from logistream.experiments.reachability_audit import verify_batch
from logistream.experiments.reachability_shortcuts import RowFirst
from logistream.experiments.versioned_rows import SparseSupports
from reproduction.row_first import trial


class RowFirstTests(unittest.TestCase):
    def test_reuse_then_withdraw(self):
        m = RowFirst()
        m.update(0, (False, 1, 2))
        m.update(1, (False, 2, 3))
        old = m.ask(1, 3)
        self.assertEqual(old.path, (1, 2))
        self.assertEqual(m.ask(1, 2).path, (1,))
        self.assertFalse(m.ask(1, 9).path)
        self.assertEqual((m.builds, m.direct, m.empty), (1, 0, 0))
        m.update(1, (True, 1, 3))
        self.assertFalse(m.trees)
        new = m.ask(1, 3)
        self.assertEqual((new.path, new.objection), ((), 3))
        self.assertFalse(verify_batch(m.history, m.tip, [(old.query, old)]))
        self.assertTrue(verify_batch(m.history, m.tip, [(new.query, new)]))

    def test_empty_row_is_reused_and_fifo_is_bounded(self):
        m = RowFirst()
        m.LIMIT = 2
        m.update(0, (False, 1, 2))
        for root in (3, 4, 3, 5):
            self.assertFalse(m.ask(root, 2).path)
        self.assertEqual(list(m.trees), [4, 5])
        self.assertEqual(m.builds, 3)

    def test_audit_rejects_corrupt_index_or_cache(self):
        m = RowFirst()
        m.update(0, (False, 1, 2))
        m.update(1, (False, 2, 3))
        q = (1, 3)
        good = m.ask(*q)
        self.assertTrue(verify_batch(m.history, m.tip, [(q, good)]))
        self.assertFalse(verify_batch(m.history[:-1], m.tip, [(q, good)]))
        self.assertFalse(verify_batch(m.history, m.tip, [((1, 2), good)]))
        self.assertFalse(verify_batch(m.history, m.tip, [(q, replace(good, path=(True, 2)))]))
        m.trees[1].clear()
        self.assertFalse(verify_batch(m.history, m.tip, [(q, m.ask(*q))]))
        m.trees.clear()
        del m.incoming[3]
        bad = m.ask(*q)
        self.assertFalse(bad.path)
        self.assertFalse(verify_batch(m.history, m.tip, [(q, bad)]))

    def test_history_and_canonical_evidence(self):
        rng = Random(4921)
        m, ref = RowFirst(), SparseSupports()
        for _ in range(200):
            slot = rng.randrange(32)
            fact = None if rng.randrange(5) == 0 else (
                rng.randrange(4) == 0, rng.randrange(7), rng.randrange(7))
            m.update(slot, fact)
            ref.update(slot, fact)
            claims = []
            for x in range(7):
                for y in range(7):
                    answer = m.ask(x, y)
                    self.assertEqual(answer, ref.ask(x, y))
                    claims.append(((x, y), answer))
            self.assertTrue(verify_batch(m.history, m.tip, claims))

    def test_partial_interval(self):
        batches = [(i, (False, i, i+1), [(0, i+1)]) for i in range(5)]
        row = trial([], batches, 2, 5)
        self.assertEqual((row["questions"], row["positives"]), (5, 5))
