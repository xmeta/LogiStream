from dataclasses import replace
from itertools import product
import unittest

from logistream.experiments.checked_rows import CachedMemory, SharedMemory


class CheckedRowsTests(unittest.TestCase):
    def test_positive_length_reachability_and_objections_across_updates(self):
        updates = [
            (0, (False, 0, 1)),
            (1, (False, 0, 1)),
            (2, (False, 1, 2)),
            (3, (True, 0, 2)),
            (4, (True, 0, 2)),
            (5, (False, 2, 0)),
            (0, None),
            (3, None),
            (1, (False, 0, 2)),
            (4, (False, 1, 1)),
            (5, None),
            (9, None),
        ]
        for memory_type in (SharedMemory, CachedMemory):
            memory = memory_type()
            active = {}
            for slot, fact in updates:
                memory.update(slot, fact)
                if fact is None:
                    active.pop(slot, None)
                else:
                    active[slot] = fact
                edges = {(x, y) for objection, x, y in active.values() if not objection}
                reachable = edges.copy()
                # On three vertices, a shortest positive-length witness has at most three edges.
                for _ in range(2):
                    reachable |= {
                        (x, z) for x, y in reachable for start, z in edges if y == start
                    }
                for query in product(range(3), repeat=2):
                    with self.subTest(memory=memory_type, slot=slot, fact=fact, query=query):
                        answer = memory.ask(*query)
                        self.assertEqual(bool(answer.path), query in reachable)
                        self.assertEqual(
                            answer.objection is not None, (True, *query) in active.values()
                        )
                        self.assertTrue(memory.check_evidence(answer, query))

    def test_shared_proves_both_components_while_cached_checks_supplied_witnesses(self):
        query = (0, 2)
        for memory_type, accepts_omission in ((SharedMemory, False), (CachedMemory, True)):
            with self.subTest(memory=memory_type):
                memory = memory_type()
                memory.update(0, (False, 0, 1))
                memory.update(1, (False, 1, 2))
                answer = memory.ask(*query)
                self.assertEqual(
                    memory.check_evidence(replace(answer, path=()), query), accepts_omission
                )
                self.assertFalse(memory.check_evidence(replace(answer, path=(True, 2)), query))

                memory.update(2, (True, *query))
                answer = memory.ask(*query)
                self.assertTrue(memory.check_evidence(answer, query))
                self.assertEqual(
                    memory.check_evidence(replace(answer, objection=None), query), accepts_omission
                )
                memory.update(0, (False, 0, 1))
                self.assertFalse(memory.check_evidence(answer, query))
                self.assertFalse(memory.check_evidence(replace(answer, tip=memory.tip), query))
                self.assertTrue(memory.check_evidence(memory.ask(*query), query))

    def test_boolean_cannot_replace_first_objection_record(self):
        query = (0, 1)
        for memory_type in (SharedMemory, CachedMemory):
            with self.subTest(memory=memory_type):
                memory = memory_type()
                memory.update(0, (True, *query))
                answer = memory.ask(*query)
                self.assertEqual(answer.objection, 1)
                self.assertTrue(memory.check_evidence(answer, query))
                self.assertFalse(memory.check_evidence(replace(answer, objection=True), query))

    def test_shared_rejects_incomplete_search_before_first_answer(self):
        memory = SharedMemory()
        memory.update(0, (False, 0, 1))
        memory.update(1, (False, 1, 2))
        memory.out[1].remove(2)
        with self.assertRaises(ValueError):
            memory.ask(0, 2)
