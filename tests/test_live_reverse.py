from collections import Counter
from dataclasses import replace
from itertools import product
from random import Random
from sys import getsizeof
import unittest

from logistream.experiments.live_reverse import LiveAudit, LiveIndex, LiveRows
from logistream.experiments.reachability_shortcuts import RowFirst
from reproduction.live_churn import measure
from reproduction.live_reverse import BUDGET


class Quick(LiveRows):
    WINDOW = 4
    THRESHOLD = 2


class LiveTests(unittest.TestCase):
    def check_partition(self, table, edges):
        seen = set()
        counts = Counter()
        for bucket, i in enumerate(table.links[:table.BUCKETS]):
            while i:
                self.assertNotIn(i, seen)
                seen.add(i)
                counts[table.sources[i], bucket] += 1
                i = table.links[table.BUCKETS + i]
        self.assertEqual(counts, Counter((x, y % table.BUCKETS) for x, y in edges))
        i = table.free
        while i:
            self.assertNotIn(i, seen)
            seen.add(i)
            i = table.links[table.BUCKETS + i]
        self.assertEqual(seen, set(range(1, table.cursor)))

    def test_identical_sources_in_colliding_buckets(self):
        m = LiveRows(BUDGET)
        for i, y in enumerate((1, 1, 1025, -1023)):
            m.update(i, (False, -5, y))
        table = m._reverse()
        self.assertEqual(table.cursor, 4)
        m.update(0, None)
        self.assertEqual(set(table.get(1)), {-5})
        m.update(1, (True, -5, 1))
        self.assertFalse(list(table.get(1)))
        m.update(2, (False, 7, 2))
        self.assertFalse(list(table.get(1025)))
        self.assertEqual(list(table.get(-1023)), [-5])
        self.assertEqual(table.recycled, 1)
        self.check_partition(table, {(-5, -1023), (7, 2)})

    def test_random_differential(self):
        rng = Random(814)
        nodes = (-1, 0, 1, 2, 1024, 1025, 4096)
        ref = RowFirst()
        engines = [Quick(cap) for cap in (0, 9000, 18000, BUDGET)]
        for m in engines:
            m._reverse()
        for _ in range(120):
            slot = rng.randrange(24)
            fact = (rng.random() < .2, rng.choice(nodes), rng.choice(nodes)) if rng.randrange(5) else None
            for m in [ref, *engines]:
                m.update(slot, fact)
            for y, x in product(nodes, repeat=2):
                expected = ref.ask(x, y)
                for m in engines:
                    self.assertEqual(m.ask(x, y), expected)
            edges = {(x, y) for (neg, x, y), _ in ref.active.values() if not neg}
            for m in engines:
                cost = sum(getsizeof(e.paths) for e in m.trees.values())
                if m.cuts:
                    cost += getsizeof(m.cuts) + sum(map(getsizeof, m.cuts.values()))
                if m.ends is not None:
                    cost += getsizeof(m.ends)
                if m.reverse is not None:
                    cost += m.reverse.size()
                    self.check_partition(m.reverse, edges)
                    for y in nodes:
                        self.assertEqual(set(m.reverse.get(y)), {x for x, z in edges if z == y})
                self.assertLessEqual(cost, m.payload_peak)
                self.assertLessEqual(m.payload_peak, m.capacity)
        self.assertGreater(sum(m.reuses for m in engines), 0)

    def test_capacity_and_source_overflow(self):
        with self.assertRaises(ValueError):
            LiveIndex({}, 65536)
        m = LiveRows(BUDGET)
        m._reverse()
        for i in range(m.EXTRA + 1):
            m.update(i, (False, i, 42))
        self.assertEqual(m.releases, 1)
        self.assertIsNone(m.reverse)
        self.assertEqual(set(m._reverse().get(42)), set(range(m.EXTRA + 1)))
        m.update(0, (False, 2**50, 42))
        self.assertIsNone(m.reverse)
        self.assertIn(2**50, m._reverse().get(42))
        self.assertIsNone(m.reverse)

    def test_pinned_proof_tracks_provenance(self):
        w = RowFirst()
        audit = LiveAudit(BUDGET)
        q = (1, 2)
        w.update(0, (False, *q))
        old = w.ask(*q)
        self.assertTrue(audit.advance(bytes(32), w.history, w.tip))
        table = audit._reference._reverse()
        tip = w.tip
        w.update(1, (False, *q))
        w.update(0, (True, *q))
        self.assertTrue(audit.advance(tip, w.history[1:], w.tip))
        self.assertIs(table, audit._reference.reverse)
        self.assertEqual(table.cursor, 2)
        self.assertFalse(audit.verify(w.tip, [(q, replace(old, tip=w.tip))]))
        self.assertTrue(audit.verify(w.tip, [(q, w.ask(*q))]))

    def test_cross_bucket_churn(self):
        stats = measure(513, True, 0)["stats"]
        self.assertEqual(stats["recycle"]["scans"], 8)
        self.assertEqual(stats["live"]["scans"], 1)
        self.assertEqual(stats["live"]["reuses"], 7)

    def test_fan_in_deletion_cost(self):
        table = LiveIndex({}, 1024)
        for x in range(1024):
            self.assertTrue(table.add(x, 1))
        table.remove(1023, 1)
        self.assertEqual(table.steps, 1)
        table.add(1023, 1)
        table.remove(0, 1)
        self.assertEqual(table.steps, 1025)
