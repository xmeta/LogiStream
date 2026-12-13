from dataclasses import replace
from itertools import product
from random import Random
import unittest

from logistream.experiments.checked_rows import SharedMemory
from logistream.experiments.versioned_rows import VersionedMemory


ROUTES = ("flush", "fifo", "select")


class VersionedRowsTests(unittest.TestCase):
    def test_seeded_updates_match_independent_closure_and_active_records(self):
        rng = Random(7)
        vertices = range(6)
        updates = [
            (rng.randrange(12), None if rng.randrange(4) == 0 else
             (rng.randrange(4) == 0, rng.choice(vertices), rng.choice(vertices)))
            for _ in range(64)
        ]
        for route in ROUTES:
            memory = VersionedMemory(route)
            shared = SharedMemory()
            active = {}
            for revision, (slot, fact) in enumerate(updates, 1):
                memory.update(slot, fact)
                shared.update(slot, fact)
                active.pop(slot, None)
                if fact is not None:
                    active[slot] = revision, fact
                records = dict(active.values())
                edges = {(x, y) for negative, x, y in records.values() if not negative}
                closure = edges.copy()
                for _ in vertices:
                    closure |= {(x, z) for x, y in closure for start, z in edges if y == start}
                for query in product(vertices, repeat=2):
                    with self.subTest(route=route, revision=revision, query=query):
                        answer = memory.ask(*query)
                        self.assertEqual(answer.tip, shared.tip)
                        self.assertEqual(answer.query, query)
                        self.assertEqual(bool(answer.path), query in closure)
                        self.assertEqual(
                            answer.objection is not None, (True, *query) in records.values()
                        )
                        if answer.objection is not None:
                            self.assertEqual(records[answer.objection], (True, *query))
                        x, target = query
                        for record in answer.path:
                            negative, start, x_next = records[record]
                            self.assertFalse(negative)
                            self.assertEqual(start, x)
                            x = x_next
                        if answer.path:
                            self.assertEqual(x, target)
                        self.assertTrue(memory.check_evidence(answer, query))

    def test_duplicate_withdrawal_rechecks_cycle_and_objection_witnesses(self):
        query = (0, 0)
        for route in ROUTES:
            with self.subTest(route=route):
                memory = VersionedMemory(route)
                for slot, fact in enumerate((
                    (False, 0, 1), (False, 0, 1), (False, 1, 0),
                    (True, 0, 0), (True, 0, 0),
                )):
                    memory.update(slot, fact)
                memory.ask(*query)
                original = memory.ask(*query)
                self.assertEqual(original.path, (1, 3))
                self.assertEqual(original.objection, 4)
                self.assertFalse(memory.check_evidence(replace(original, path=()), query))
                self.assertFalse(memory.check_evidence(replace(original, objection=None), query))

                memory.update(0, None)
                memory.update(3, None)
                revised = memory.ask(*query)
                self.assertEqual(revised.path, (2, 3))
                self.assertEqual(revised.objection, 5)
                self.assertFalse(memory.check_evidence(original, query))
                self.assertFalse(
                    memory.check_evidence(replace(original, tip=revised.tip), query)
                )
                self.assertTrue(memory.check_evidence(revised, query))

                memory.update(1, None)
                self.assertFalse(memory.ask(*query).path)

    def test_retained_row_count_is_bounded(self):
        for route in ("fifo", "select"):
            with self.subTest(route=route):
                memory = VersionedMemory(route)
                for root in range(300):
                    memory.update(root, (False, root, 300))
                for root in range(300):
                    memory.ask(root, 300)
                    self.assertTrue(memory.ask(root, 300).path)
                    self.assertLessEqual(len(memory.trees), 256)
