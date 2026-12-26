from dataclasses import replace
from random import Random
import unittest

from logistream.experiments.incremental_audit import IncrementalAudit
from logistream.experiments.reachability_audit import verify_batch
from logistream.experiments.reachability_shortcuts import RowFirst


class IncrementalAuditTests(unittest.TestCase):
    def setUp(self):
        self.m = RowFirst()
        self.audit = IncrementalAudit(retain=True)

    def append(self, slot, fact):
        old = self.m.tip
        self.m.update(slot, fact)
        self.assertTrue(self.audit.advance(old, self.m.history[-1:], self.m.tip))

    def check(self, q):
        a = self.m.ask(*q)
        self.assertTrue(self.audit.verify(self.m.tip, [(q, a)]))
        return a

    def test_dependencies_and_duplicate_replacement(self):
        self.check((0, 2))
        self.append(0, (False, 0, 1))
        self.check((0, 2))
        self.append(1, (False, 1, 2))
        a = self.check((0, 2))
        self.assertEqual(a.path, (1, 2))
        self.append(2, (False, 3, 4))
        self.check((0, 2))
        self.assertEqual(self.audit.counts, (3, 1))
        self.append(3, (True, 0, 2))
        self.assertEqual(self.check((0, 2)).objection, 4)
        self.assertEqual(self.audit.counts, (3, 2))
        self.append(4, (False, 1, 2))
        self.append(1, None)
        current = self.check((0, 2))
        self.assertEqual(current.path, (1, 5))
        self.assertFalse(self.audit.verify(self.m.tip, [(current.query, replace(current, path=a.path))]))
        self.append(4, None)
        self.assertEqual(self.check((0, 2)).path, ())

    def test_bad_suffix_requires_replay(self):
        self.m.update(0, (False, 1, 2))
        self.m.update(1, (False, 2, 3))
        h = self.m.history
        for suffix in (h[:1], h[::-1], h+h, [b"["], [b"[true,null]"],
                       [b"[0,[false,true,2]]"], [b"[0, null]"]):
            a = IncrementalAudit()
            self.assertFalse(a.advance(bytes(32), suffix, self.m.tip))
            self.assertFalse(a.verify(bytes(32), []))
            self.assertFalse(a.advance(bytes(32), h, self.m.tip))
        self.assertTrue(self.audit.advance(bytes(32), h, self.m.tip))
        self.assertFalse(self.audit.advance(bytes(32), h, self.m.tip))
        self.check((1, 3))

    def test_interrupt_blocks_partial_state(self):
        self.m.update(0, (False, 1, 2))

        def broken():
            yield self.m.history[0]
            raise OSError("interrupted")

        with self.assertRaises(OSError):
            self.audit.advance(bytes(32), broken(), self.m.tip)
        self.assertFalse(self.audit.verify(self.m.tip, []))

    def test_differential_and_rejection(self):
        rng = Random(923)
        for _ in range(200):
            fact = None if rng.randrange(4) == 0 else (
                rng.randrange(4) == 0, rng.randrange(6), rng.randrange(6))
            self.append(rng.randrange(24), fact)
            claims = [((x, y), self.m.ask(x, y)) for x in range(6) for y in range(6)]
            self.assertTrue(verify_batch(self.m.history, self.m.tip, claims))
            self.assertTrue(self.audit.verify(self.m.tip, claims))
            q, a = rng.choice(claims)
            for bad in (replace(a, tip=bytes(32)), replace(a, path=a.path+(0,)),
                        replace(a, objection=0), replace(a, query=(6, 7))):
                self.assertFalse(self.audit.verify(self.m.tip, [(q, bad)]))
            self.assertTrue(self.audit.verify(self.m.tip, [(q, a)]))

    def test_default_keeps_ledger_but_flushes_rows(self):
        self.audit = IncrementalAudit()
        self.append(1, (False, 0, 1))
        self.check((0, 1))
        self.append(2, (False, 2, 3))
        self.check((0, 1))
        self.assertEqual(self.audit.counts, (2, 0))
