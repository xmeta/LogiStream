import unittest

from logistream.core.semantic_core import Snapshot, verify
from reproduction.index_reuse import Bound, batch

A, B, C = (("likes", "x", y) for y in "abc")
RULES = ((B, (A,)), (C, (B,)))


class IndexReuseTest(unittest.TestCase):
    def setUp(self):
        self.s = Snapshot(1, frozenset([A]), RULES)
        self.i = Bound(self.s, None)
        self.proof = self.i.checked(C)[1]
        self.assertTrue(verify(self.s, self.i.identity, C, self.proof))

    def test_changed_facts_rebind_and_wrong_query(self):
        self.assertFalse(verify(self.s, self.i.identity, B, self.proof))
        for facts, status in [(frozenset(), "NONDERIVED"), (frozenset([A, B]), "PROVED")]:
            current = Snapshot(2, facts, tuple(list(RULES)))
            self.assertIsNot(current.rules, self.s.rules)
            j = Bound(current, self.i)
            self.assertIs(j.head, self.i.head)
            self.assertFalse(verify(current, self.i.identity, C, self.proof))
            self.assertEqual(j.checked(C)[0], status)
            self.assertEqual(j.checked(C), Bound(current, None).checked(C))

    def test_changed_rules_including_reorder(self):
        for rules in (RULES[::-1], RULES[:1], ((B, (C,)), RULES[1])):
            current = Snapshot(1, self.s.facts, rules)
            j = Bound(current, self.i)
            self.assertIsNot(j.head, self.i.head)
            for identity in (self.i.identity, j.identity):
                self.assertFalse(verify(current, identity, C, self.proof))
            self.assertEqual(j.checked(C), Bound(current, None).checked(C))

    def test_cold_and_repeated(self):
        for reuse, builds in [(False, [True] * 4), (True, [True, False, False, False])]:
            rows = batch([self.s] * 4, C, reuse)
            self.assertEqual([row[2] for row in rows], builds)
            self.assertTrue(all(row[1][1] == self.proof for row in rows))
