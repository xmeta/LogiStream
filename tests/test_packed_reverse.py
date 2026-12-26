from dataclasses import replace
from itertools import product
from random import Random
from sys import getsizeof
import unittest

from logistream.experiments.packed_reverse import Reverse, ReverseAudit, ReverseRows
from logistream.experiments.reachability_shortcuts import RowFirst
from reproduction.packed_reverse import BUDGET, cases, compare


class Quick(ReverseRows):
    WINDOW = 4
    THRESHOLD = 2


class ReverseTests(unittest.TestCase):
    def test_duplicates_collisions_and_withdrawals(self):
        m = ReverseRows(BUDGET)
        for i, edge in enumerate(((0, 1), (0, 1), (1, 1025), (2, -1023), (1, 1))):
            m.update(i, (False, *edge))
        index = m._reverse()
        self.assertCountEqual(index.get(1), [0, 0, 1])
        self.assertEqual(list(index.get(1025)), [1])
        self.assertEqual(list(index.get(-1023)), [2])
        m.update(0, (True, 0, 1))
        self.assertCountEqual(index.get(1), [0, 1])
        m.update(1, (False, 4, 1))
        self.assertCountEqual(index.get(1), [4, 1])
        self.assertIs(index, m._reverse())

    def test_second_use_and_insufficient_capacity(self):
        for budget in (0, 9000, BUDGET):
            m = ReverseRows(budget, delay=True)
            m.update(0, (False, 1, 2))
            self.assertEqual(m._reverse().get(2), [1])
            self.assertIsNone(m.reverse)
            self.assertEqual(list(m._reverse().get(2)), [1])
            self.assertEqual(m.reverse is not None, budget == BUDGET)
            self.assertLessEqual(m.used + m.mask_bytes, budget)

    def test_full_chain_discard_then_rebuild(self):
        m = ReverseRows(BUDGET)
        m.update(0, (False, 1, 2))
        m._reverse()
        for i in range(Reverse.EXTRA):
            m.update(0, (False, 1, 2))
        self.assertIsNotNone(m.reverse)
        m.update(0, (False, 3, 2))
        self.assertIsNone(m.reverse)
        self.assertEqual(m.releases, 1)
        self.assertEqual(list(m._reverse().get(2)), [3])
        self.assertEqual(m.scans, 2)
        table = m.reverse
        cursor = table.cursor
        self.assertFalse(table.add(1 << (table.table.itemsize * 8), 2))
        self.assertEqual(table.cursor, cursor)

    def test_random_updates_and_full_cost(self):
        rng = Random(810)
        nodes = (-1, 0, 1, 2, 1024, 1025, 4096)
        ref = RowFirst()
        engines = [Quick(cap, delay) for delay in (False, True) for cap in (0, 9000, 18000, BUDGET)]
        for _ in range(120):
            slot = rng.randrange(24)
            fact = (rng.random() < .2, rng.choice(nodes), rng.choice(nodes)) if rng.randrange(5) else None
            for m in [ref, *engines]:
                m.update(slot, fact)
            for y, x in product(nodes, repeat=2):
                expected = ref.ask(x, y)
                for m in engines:
                    self.assertEqual(m.ask(x, y), expected)
            for m in engines:
                cost = sum(getsizeof(e.paths) for e in m.trees.values())
                if m.cuts:
                    cost += getsizeof(m.cuts) + sum(map(getsizeof, m.cuts.values()))
                if m.ends is not None:
                    cost += getsizeof(m.ends)
                if m.reverse is not None:
                    cost += m.reverse.size()
                    for y in nodes:
                        self.assertCountEqual(m.reverse.get(y), [x for (neg, x, z), _ in
                                              ref.active.values() if not neg and z == y])
                self.assertLessEqual(cost, m.payload_peak)
                self.assertLessEqual(m.payload_peak, m.capacity)
        self.assertGreater(sum(m.reuses for m in engines), 0)

    def test_pinned_negative_invalidated_on_insertion(self):
        writer = RowFirst()
        audit = ReverseAudit(BUDGET)
        for x in range(64):
            writer.update(x, (False, x, 90))
        writer.update(64, (False, 100, 101))
        writer.update(65, (False, 101, 102))
        tip = writer.tip
        claims = [((x, 102), writer.ask(x, 102)) for x in range(64)]
        self.assertTrue(audit.advance(bytes(32), writer.history, tip))
        self.assertTrue(audit.verify(tip, claims))
        self.assertIn(102, audit._reference.cuts)
        writer.update(66, (False, 90, 100))
        self.assertTrue(audit.advance(tip, writer.history[66:], writer.tip))
        q, old = claims[0]
        self.assertFalse(audit.verify(writer.tip, [(q, replace(old, tip=writer.tip))]))
        self.assertTrue(audit.verify(writer.tip, [(q, writer.ask(*q))]))

    def test_replay(self):
        before = (list(range(10)), {(i, i+1) for i in range(8)})
        after = (before[0], before[1] - {(3, 4)})
        for args in cases(before, after, 810):
            compare(args, 810, False)

    def test_recycle_only_dead_same_bucket_entries(self):
        m = ReverseRows(BUDGET, recycle=True)
        m.update(0, (False, 0, 2))
        m.update(1, (False, 1, 2))
        index = m._reverse()
        for i in range(Reverse.EXTRA):
            m.update(0, (False, 0, 2))
        m.update(0, (False, 4, 1026))
        self.assertIs(m.reverse, index)
        self.assertEqual(list(index.get(2)), [1])
        self.assertEqual(list(index.get(1026)), [4])
        self.assertFalse(index.add(2**64, 2))
        m.update(0, (False, 5, 3))
        self.assertIsNone(m.reverse)
        self.assertEqual(list(m._reverse().get(3)), [5])

    def test_churn_boundary(self):
        from reproduction.reverse_churn import compare
        stats = compare(513)["stats"]
        self.assertEqual(stats["keep"]["scans"], 8)
        self.assertEqual(stats["recycle"]["scans"], 1)
        self.assertEqual(stats["recycle"]["reuses"], 7)
