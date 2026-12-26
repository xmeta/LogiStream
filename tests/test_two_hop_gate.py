from collections import Counter
from itertools import product
from random import Random
import unittest

from logistream.experiments.reachability_shortcuts import RowFirst
from logistream.experiments.two_hop_gate import TwoHopRows
from reproduction.two_hop_gate import BUDGET, compare
from reproduction.folding_masks import workloads


class Tiny(TwoHopRows):
    SLOTS = 2
    SATURATED = 3


class TwoHopTests(unittest.TestCase):
    def check_table(self, rows):
        edges = {(x, y) for (neg, x, y), _ in rows.active.values() if not neg}
        middle = {y for _, y in edges}
        expected = Counter(y % rows.SLOTS for x, y in edges if x in middle)
        self.assertEqual({i: n for i, n in enumerate(rows.ends) if n}, expected)

    def test_single_edits_including_loops(self):
        pairs = list(product(range(3), repeat=2))
        for flags in range(512):
            writer = RowFirst()
            rows = TwoHopRows(BUDGET)
            for i, (x, y) in enumerate(pairs):
                if flags >> i & 1:
                    for m in (writer, rows):
                        m.update(i, (False, x, y))
            for i, (x, y) in enumerate(pairs):
                fact = False, x, y
                present = flags >> i & 1
                for m in (writer, rows):
                    m.update(i, None if present else fact)
                self.check_table(rows)
                for q in pairs:
                    self.assertEqual(rows.ask(*q), writer.ask(*q))
                for m in (writer, rows):
                    m.update(i, fact if present else None)

    def test_saturated_bucket_never_denies(self):
        m = Tiny(BUDGET)
        m.update(0, (False, 0, 1))
        for i in range(1, 6):
            m.update(i, (False, 1, i * 2))
        for i in range(1, 5):
            m.update(i, None)
        self.assertEqual(m.ends[0], 3)
        self.assertEqual(m.ask(0, 10).path, (1, 6))
        m.update(0, None)
        self.assertEqual(m.ends[0], 3)
        self.assertFalse(m.ask(0, 10).path)

    def test_duplicate_supports_objections_and_overwrites(self):
        nodes = (-1, 0, 1, 4096, 4097, 8192)
        writer = RowFirst()
        rows = TwoHopRows(BUDGET)
        fallback = TwoHopRows(0)
        rng = Random(769)
        for _ in range(300):
            slot = rng.randrange(24)
            fact = (rng.random() < .2, rng.choice(nodes), rng.choice(nodes)) if rng.randrange(5) else None
            for m in (writer, rows, fallback):
                m.update(slot, fact)
            self.check_table(rows)
            for q in product(nodes, repeat=2):
                expected = writer.ask(*q)
                self.assertEqual(rows.ask(*q), expected)
                self.assertEqual(fallback.ask(*q), expected)
            self.assertLessEqual(rows.used + rows.mask_bytes, BUDGET)
            self.assertEqual(fallback.payload_peak, 0)

    def test_not_a_proof_of_reachability(self):
        rows = TwoHopRows(BUDGET)
        rows.update(0, (False, 1, 2))
        rows.update(1, (False, 3, 4))
        rows.update(2, (True, 1, 4))
        answer = rows.ask(1, 4)
        self.assertEqual((answer.path, answer.objection, rows.excluded), ((), 3, 1))
        rows.update(3, (False, 5, 3))
        self.assertFalse(rows.ask(1, 4).path)
        self.assertEqual(rows.excluded, 1)
        self.assertEqual(rows.ask(5, 4).path, (4, 2))

    def test_replay(self):
        before = (list(range(32)), {(0, 1), (1, 2)})
        after = (before[0], {(0, 1), (1, 3)})
        for args in workloads(before, after, seed=769):
            compare(*args)
