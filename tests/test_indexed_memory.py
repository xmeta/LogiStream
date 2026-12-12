from dataclasses import replace
from itertools import product
import unittest

from logistream.experiments.indexed_memory import IndexedMemory
from logistream.experiments.revision_forest import Memory


class IndexedMemoryTests(unittest.TestCase):
    def test_matches_flush_across_revisions(self):
        indexed = IndexedMemory()
        baseline = Memory("flush")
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
            (9, None),
        ]
        for update in updates:
            indexed.update(*update)
            baseline.update(*update)
            for query in product(range(3), repeat=2):
                with self.subTest(update=update, query=query):
                    expected = baseline.ask(*query)
                    self.assertEqual(indexed.ask(*query), expected)
                    self.assertTrue(indexed.check_evidence(expected, query))

    def test_rejects_invalid_witnesses_and_old_evidence(self):
        memory = IndexedMemory()
        query = (0, 2)
        memory.update(0, (False, 0, 1))
        memory.update(1, (False, 1, 2))
        memory.update(2, (True, 0, 2))
        original = memory.ask(*query)
        self.assertTrue(memory.check_evidence(original, query))

        invalid = [
            replace(original, path=(2, 1)),
            replace(original, path=(1,)),
            replace(original, path=(3,)),
            replace(original, path=(True, 2)),
            replace(original, path=(0, 2)),
            replace(original, path=(1, 4)),
            replace(original, objection=1),
            replace(original, objection=True),
        ]
        for answer in invalid:
            with self.subTest(answer=answer):
                self.assertFalse(memory.check_evidence(answer, query))
        self.assertFalse(memory.check_evidence(original, (0, 1)))

        memory.update(0, (False, 0, 1))
        self.assertFalse(memory.check_evidence(original, query))
        self.assertFalse(memory.check_evidence(replace(original, tip=memory.tip), query))
        current = memory.ask(*query)
        self.assertTrue(memory.check_evidence(current, query))
        memory.update(2, None)
        self.assertFalse(memory.check_evidence(replace(current, tip=memory.tip), query))

    def test_rejects_changes_to_witness_history_bytes(self):
        for record, changed in [
            (0, b"[0,[false,0,7]]"),
            (1, b"[1, [true,0,1]]"),
        ]:
            with self.subTest(record=record):
                memory = IndexedMemory()
                query = (0, 1)
                memory.update(0, (False, *query))
                memory.update(1, (True, *query))
                answer = memory.ask(*query)
                self.assertTrue(memory.check_evidence(answer, query))
                memory.history[record] = changed
                self.assertFalse(memory.check_evidence(answer, query))
