from itertools import product
from random import Random
import unittest

from logistream.experiments.reusable_cuts import CutMemory


class ReusableCutTests(unittest.TestCase):
    def assert_boundaries(self, memory, active):
        edges = {(source, target) for objection, source, target in active.values()
                 if not objection}
        self.assertLessEqual(len(memory.cuts), 8)
        for cut in memory.cuts:
            crossings = sum(
                (source in cut.members and target not in cut.members)
                if cut.forward else
                (target in cut.members and source not in cut.members)
                for source, target in edges
            )
            self.assertEqual(cut.crossings, crossings)
            if memory.drop:
                self.assertEqual(crossings, 0)
        return edges

    def assert_answer(self, memory, active, query, reachable):
        answer = memory.ask(*query)
        self.assertTrue(memory.check_evidence(answer, query))
        self.assertEqual(bool(answer.path), reachable)
        objections = {record for record, fact in active.items() if fact == (True, *query)}
        if objections:
            self.assertIn(answer.objection, objections)
        else:
            self.assertIsNone(answer.objection)
        vertex = query[0]
        for record in answer.path:
            objection, source, target = active[record]
            self.assertFalse(objection)
            self.assertEqual(source, vertex)
            vertex = target
        if reachable:
            self.assertEqual(vertex, query[1])
        return answer

    def test_reverse_cut_tracks_distinct_bridges_and_restores(self):
        query = (0, 3)
        for route in ("count", "drop"):
            with self.subTest(route=route):
                memory = CutMemory(route)
                active, slots = {}, {}
                revision = 0

                def update(slot, fact):
                    nonlocal revision
                    revision += 1
                    active.pop(slots.pop(slot, None), None)
                    memory.update(slot, fact)
                    if fact is not None:
                        slots[slot] = revision
                        active[revision] = fact
                    self.assert_boundaries(memory, active)

                update(0, (False, 0, 1))
                update(1, (False, 0, 2))
                update(2, (False, 1, 0))
                update(3, (True, *query))
                self.assert_answer(memory, active, (0, 0), True)
                old = self.assert_answer(memory, active, query, False)
                cut, = memory.cuts
                self.assertFalse(cut.forward)
                self.assertEqual(cut.members, {3})

                changes = (
                    (4, (False, 3, 1), 0),
                    (5, (False, 1, 3), 1),
                    (6, (False, 1, 3), 1),
                    (7, (False, 2, 3), 2),
                    (5, None, 2),
                    (6, None, 1),
                    (7, None, 0),
                )
                for slot, fact, crossings in changes:
                    update(slot, fact)
                    if route == "count" or slot == 4:
                        self.assertTrue(any(saved is cut for saved in memory.cuts))
                        self.assertEqual(cut.crossings, crossings)
                    else:
                        self.assertFalse(any(saved is cut for saved in memory.cuts))
                    self.assert_answer(memory, active, query, bool(crossings))
                    self.assertFalse(memory.check_evidence(old, query))
                self.assertEqual(memory.restored_hits, int(route == "count"))
                self.assert_answer(memory, active, (3, 3), False)

    def test_seed_7_revisions_match_positive_length_closure(self):
        vertices = range(4)
        queries = tuple(product(vertices, repeat=2))
        rng = Random(7)
        revisions = [
            (rng.randrange(8), None if rng.randrange(4) == 0 else
             (rng.randrange(4) == 0, rng.choice(vertices), rng.choice(vertices)))
            for _ in range(64)
        ]
        for route in ("count", "drop"):
            memory = CutMemory(route)
            active, slots = {}, {}
            for revision, (slot, fact) in enumerate(revisions, 1):
                with self.subTest(route=route, revision=revision):
                    memory.update(slot, fact)
                    active.pop(slots.pop(slot, None), None)
                    if fact is not None:
                        slots[slot] = revision
                        active[revision] = fact
                    closure = self.assert_boundaries(memory, active)
                    for k in vertices:
                        closure |= {(source, target) for source, target in queries
                                    if (source, k) in closure and (k, target) in closure}
                    for query in queries:
                        self.assert_answer(memory, active, query, query in closure)
                    self.assert_boundaries(memory, active)
