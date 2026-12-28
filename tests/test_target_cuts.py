from dataclasses import replace
from itertools import product
from random import Random
from sys import getsizeof
import unittest

from logistream.experiments.reachability_shortcuts import RowFirst
from logistream.experiments.target_cuts import TargetAudit, TargetRows
from reproduction.target_cuts import BUDGET, KINDS, MODES, run, workload


class Fast(TargetRows):
    WINDOW = 8
    THRESHOLD = 2
    LIMIT_CUTS = 2


class TargetTests(unittest.TestCase):
    def test_coverage_and_invalidation(self):
        m = Fast(BUDGET, "frequency")
        for i, edge in enumerate(((0, 1), (2, 3), (3, 4), (2, 3))):
            m.update(i, (False, *edge))
        for _ in range(9):
            self.assertEqual(m.ask(0, 4).path, ())
        self.assertEqual(m.cuts[4], {2, 3, 4})
        self.assertEqual(m.hits, 1)
        m.update(1, None)
        m.update(4, (True, 0, 4))
        self.assertEqual(m.ask(0, 4).objection, 6)
        self.assertEqual(m.invalidated, 0)
        m.update(5, (False, 1, 2))
        self.assertEqual(m.invalidated, 1)
        self.assertEqual(m.ask(0, 4).path, (1, 7, 4, 3))

    def test_repeated_row_is_not_expensive(self):
        m = Fast(BUDGET, "miss")
        for i in range(3):
            m.update(i, (False, i, i + 1))
        for _ in range(24):
            m.ask(2, 2)
            m.ask(1, 3)
        self.assertEqual(m.scans, 0)

    def test_all_pairs_after_each_update(self):
        rng = Random(801)
        nodes = (-1, 0, 1, 2, 4096, 4097, 8192)
        ref = RowFirst()
        engines = [Fast(b, p) for b in (0, 8900, BUDGET) for p in ("miss", "frequency")]
        for i in range(120):
            fact = (rng.random() < .2, rng.choice(nodes), rng.choice(nodes)) if i % 5 else None
            slot = rng.randrange(26)
            for m in [ref, *engines]:
                m.update(slot, fact)
            for y, x in product(nodes, repeat=2):
                answer = ref.ask(x, y)
                for m in engines:
                    self.assertEqual(m.ask(x, y), answer)
            for m in engines:
                self.assertLessEqual(len(m.cuts), m.LIMIT_CUTS)
                self.assertLessEqual(m.payload_peak, m.capacity)
                if m.cuts:
                    size = getsizeof(m.cuts) + sum(map(getsizeof, m.cuts.values()))
                    self.assertLessEqual(m.used + m.base_bytes + size, m.capacity)
                for t, cut in m.cuts.items():
                    self.assertIn(t, cut)
                    self.assertTrue(all(x in cut for x, ys in m.out.items() if cut.intersection(ys)))
        self.assertTrue(any(m.hits for m in engines))

    def test_stale_negative_rejected(self):
        writer = RowFirst()
        audit = TargetAudit(BUDGET, "frequency")
        for i, edge in enumerate(((0, 1), (2, 3), (3, 4))):
            writer.update(i, (False, *edge))
        tip = writer.tip
        q = 0, 4
        old = writer.ask(*q)
        self.assertTrue(audit.advance(bytes(32), writer.history, tip))
        self.assertTrue(audit.verify(tip, [(q, old)] * 257))
        self.assertEqual(audit._reference.hits, 1)
        writer.update(3, (False, 1, 2))
        self.assertTrue(audit.advance(tip, writer.history[3:], writer.tip))
        self.assertFalse(audit.verify(writer.tip, [(q, replace(old, tip=writer.tip))]))
        self.assertTrue(audit.verify(writer.tip, [(q, writer.ask(*q))]))

    def test_small_replay(self):
        before = (list(range(10)), {(i, i+1) for i in range(8)})
        after = (before[0], before[1] - {(3, 4)})
        for k in KINDS:
            args = workload(before, after, k, 802)
            for mode in MODES:
                run(*args, mode)
