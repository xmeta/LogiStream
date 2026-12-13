from dataclasses import replace
from itertools import product
from random import Random
import unittest

from reproduction.release_delta import stream
from reproduction.versioned_rows import oracle
from logistream.experiments.checked_rows import SharedMemory
from logistream.experiments.versioned_rows import SparseSupports, VersionedMemory


ROUTES = ("flush", "fifo", "select", "sparse")


class VersionedRowsTests(unittest.TestCase):
    def test_new_release_slots_do_not_shift_record_numbers(self):
        nodes = [1, 2, 3]
        initial, batches = stream((nodes, {(1, 2), (2, 3)}), (nodes, {(1, 3)}), 7)
        answers = list(oracle(initial, batches))
        self.assertEqual(answers[-1][0], {5: (False, 1, 3)})
        self.assertEqual([labels[0] for _, labels in answers],
                         [(False, False), (False, False), (True, False)])

    def test_sparse_multiple_withdrawals(self):
        memory = SparseSupports()
        for slot in range(6):
            memory.update(slot, (slot >= 3, 1, 2))
        for slot in (1, 3, 0, 5):
            memory.update(slot, None)
        self.assertEqual(memory._records, {})
        answer = memory.ask(1, 2)
        self.assertEqual((answer.path, answer.objection), ((3,), 5))
        for slot in (2, 4):
            memory.update(slot, None)
        self.assertFalse(memory.check_evidence(answer, (1, 2)))
        answer = memory.ask(1, 2)
        self.assertEqual((answer.path, answer.objection), ((), None))

    def test_source_outside_previous_lineage_then_new_connection(self):
        m = VersionedMemory("fifo")
        m.update(0, (False, 0, 1))
        self.assertEqual(m.ask(0, 3).path, ())
        m.update(1, (False, 2, 3))
        m.update(2, (True, 0, 3))
        denied = m.ask(0, 3)
        self.assertEqual((denied.path, denied.objection, m.reused), ((), 3, 1))
        m.update(3, (False, 1, 2))
        self.assertEqual(m.ask(0, 3).path, (1, 4, 2))
        self.assertFalse(m.check_evidence(replace(denied, tip=m.tip), (0, 3)))
        m.update(3, None)
        m.update(4, (False, 1, 3))
        self.assertEqual(m.ask(0, 3).path, (1, 6))

    def test_select_uses_prior_window_including_oldest(self):
        for gap in (255, 256):
            m = VersionedMemory("select")
            m.ask(1, 0)
            self.assertNotIn(1, m.trees)
            for n in range(gap):
                m.ask(n + 2, 0)
            m.ask(1, 0)
            self.assertEqual(1 in m.trees, gap == 255)
            self.assertLessEqual(len(m._counts), 256)

    def test_search_corruption_is_not_a_negative(self):
        for policy in ROUTES:
            m = SparseSupports() if policy == "sparse" else VersionedMemory(policy)
            m.update(1, (False, 1, 2))
            m.out[1].clear()
            with self.assertRaisesRegex(ValueError, "incomplete row"):
                m.ask(1, 2)

    def test_seeded_updates_match_independent_closure_and_active_records(self):
        rng = Random(7)
        vertices = range(6)
        updates = [
            (rng.randrange(12), None if rng.randrange(4) == 0 else
             (rng.randrange(4) == 0, rng.choice(vertices), rng.choice(vertices)))
            for _ in range(64)
        ]
        for route in ROUTES:
            memory = SparseSupports() if route == "sparse" else VersionedMemory(route)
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
                memory = SparseSupports() if route == "sparse" else VersionedMemory(route)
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
