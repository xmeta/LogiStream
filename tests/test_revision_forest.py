from dataclasses import replace
from itertools import product
import unittest

from logistream.experiments.revision_forest import Memory
from reproduction.revision_forest import ORDERS, stream, oracle, replay, score


class RevisionTests(unittest.TestCase):
    def test_every_single_toggle_on_three_vertices(self):
        edges = list(product(range(3), repeat=2))
        for mask in range(512):
            initial = [(False, *edge) if mask & (1 << i) else None
                       for i, edge in enumerate(edges)]
            # Empty slots use an explicit withdrawal during initialization.
            for i, edge in enumerate(edges):
                m = Memory("retain")
                for j, fact in enumerate(initial):
                    m.update(j, fact)
                for q in edges:
                    m.ask(*q)
                new = None if initial[i] else (False, *edge)
                m.update(i, new)
                slots = {j + 1: f for j, f in enumerate(initial) if f and j != i}
                if new:
                    slots[10] = new
                closure = {f[1:] for f in slots.values()}
                for _ in range(2):
                    closure |= {(a, d) for a, b in closure for c, d in closure if b == c}
                for q in edges:
                    a = m.ask(*q)
                    self.assertTrue(m.check_evidence(a, q))
                    score(slots, q, a, (q in closure, False))

    def test_duplicates_conflict_and_alternate(self):
        m = Memory("retain")
        for i, edge in enumerate([(0, 1), (0, 1), (1, 2), (0, 2)]):
            m.update(i, (False, *edge))
        q = (0, 2)
        first = m.ask(*q)
        m.update(4, (True, *q))
        self.assertFalse(m.check_evidence(first, q))
        both = m.ask(*q)
        self.assertEqual((both.path, both.objection), ((4,), 5))
        m.update(3, None)
        alt = m.ask(*q)
        self.assertEqual(alt.path, (1, 3))
        m.update(0, None)
        self.assertEqual(m.ask(*q).path, (2, 3))
        self.assertEqual(m.builds, 2)
        self.assertFalse(m.check_evidence(replace(alt, tip=m.tip), q))
        self.assertFalse(m.check_evidence(m.ask(*q), (1, 2)))
        m.update(1, None)
        self.assertEqual(m.ask(*q).path, ())
        m.update(4, None)
        self.assertIsNone(m.ask(*q).objection)
        self.assertFalse(m.check_evidence(replace(both, tip=m.tip, path=()), q))

    def test_small_stream(self):
        a, b = stream(7, 100, 16, False, 8)
        truth = list(oracle(a, b, 8))
        for route in ORDERS[0]:
            replay(route, a, b, truth)
