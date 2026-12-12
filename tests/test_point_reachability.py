from dataclasses import replace
from itertools import product
import unittest

from logistream.experiments.point_reachability import PointMemory


ROUTES = ("early", "both", "filtered")
VERTICES = range(3)
QUERIES = tuple(product(VERTICES, repeat=2))


class PointReachabilityTests(unittest.TestCase):
    def test_bridge_added_then_removed(self):
        m = PointMemory("filtered")
        m.update(0, (False, 0, 1))
        m.update(1, (False, 2, 3))
        m.update(2, (True, 0, 3))
        self.assertNotEqual(m._root(0), m._root(3))
        self.assertEqual(m.ask(0, 3).objection, 3)
        m.update(3, (False, 1, 2))
        linked = m.ask(0, 3)
        self.assertEqual(linked.path, (1, 4, 2))
        self.assertEqual(linked.objection, 3)
        m.update(3, None)
        self.assertEqual(m._root(0), m._root(3))
        self.assertFalse(m.check_evidence(linked, (0, 3)))
        self.assertEqual(m.ask(0, 3).path, ())

    def assert_witness(self, memory, query, active, reachable, objected=False):
        answer = memory.ask(*query)
        self.assertTrue(memory.check_evidence(answer, query))
        self.assertEqual(bool(answer.path), reachable)
        self.assertEqual(answer.objection is not None, objected)
        vertex, target = query
        for record in answer.path:
            self.assertIn(record, active)
            objection, source, next_vertex = active[record]
            self.assertFalse(objection)
            self.assertEqual(source, vertex)
            vertex = next_vertex
        if reachable:
            self.assertEqual(vertex, target)
        if objected:
            self.assertEqual(active.get(answer.objection), (True, *query))
        return answer

    def test_every_three_vertex_graph_and_query(self):
        for mask in range(1 << len(QUERIES)):
            active = {i + 1: (False, *q) for i, q in enumerate(QUERIES)
                      if mask & (1 << i)}
            closure = {fact[1:] for fact in active.values()}
            for k in VERTICES:
                closure |= {(i, j) for i, j in QUERIES
                            if (i, k) in closure and (k, j) in closure}
            for route in ROUTES:
                memory = PointMemory(route)
                for i in range(len(QUERIES)):
                    memory.update(i, active.get(i + 1))
                for query in QUERIES:
                    with self.subTest(route=route, mask=mask, query=query):
                        self.assert_witness(memory, query, active, query in closure)

    def test_revisions_duplicates_objections_and_cycles(self):
        query = (0, 0)
        for route in ROUTES:
            with self.subTest(route=route):
                memory = PointMemory(route)
                first_edge = (False, 0, 1)
                objection = (True, *query)
                active = {1: first_edge, 2: first_edge, 3: (False, 1, 0),
                          4: objection, 5: objection}
                for record, assertion in active.items():
                    memory.update(record - 1, assertion)
                old = self.assert_witness(memory, query, active, True, True)

                # Withdraw the exact support and objection used by the old answer.
                for record in (old.path[0], old.objection):
                    memory.update(record - 1, None)
                    del active[record]
                current = self.assert_witness(memory, query, active, True, True)
                self.assertFalse(memory.check_evidence(old, query))
                self.assertFalse(memory.check_evidence(current, (0, 1)))
                for stale in (replace(current, path=old.path),
                              replace(current, objection=old.objection)):
                    self.assertFalse(memory.check_evidence(stale, query))

                memory.update(2, (False, 1, 2))
                del active[3]
                active[8] = (False, 1, 2)
                self.assert_witness(memory, query, active, False, True)
                self.assert_witness(memory, (0, 2), active, True)

                memory.update(current.objection - 1, (False, *query))
                del active[current.objection]
                active[9] = (False, *query)
                self.assert_witness(memory, query, active, True)
