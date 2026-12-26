from dataclasses import replace
from random import Random
import unittest

from logistream.experiments.adaptive_audit import AdaptiveAudit, DemandRows, GraceRows, GraceAudit
from logistream.experiments.reachability_audit import verify_batch
from logistream.experiments.reachability_shortcuts import RowFirst


class AdaptiveAuditTests(unittest.TestCase):
    def test_batch_accumulates_both_old_and_new_sources(self):
        m = DemandRows()
        m.update(0, (False, 1, 2))
        m.update(1, (False, 2, 3))
        self.assertEqual(m.ask(1, 3).path, (1, 2))
        self.assertFalse(m.ask(4, 3).path)
        m.update(1, (False, 4, 3))
        m.update(2, (True, 1, 3))
        self.assertFalse(m.ask(1, 3).path)
        self.assertEqual(m.ask(4, 3).path, (3,))
        self.assertEqual(m.reused, 0)

    def test_reuse_empty_and_expire_unrequested_rows(self):
        m = DemandRows()
        m.ask(1, 2)
        m.ask(2, 3)
        m.update(0, (True, 1, 2))
        self.assertEqual(m.ask(1, 2).objection, 1)
        self.assertEqual(m.reused, 1)
        m.update(1, None)
        m.ask(2, 3)
        self.assertEqual((m.builds, m.reused), (3, 1))

    def test_shared_budget_and_dirty_overflow(self):
        m = DemandRows()
        m.LIMIT = 3
        for x in range(3):
            m.ask(x, x)
        m.update(100, None)
        for x in range(3, 10):
            m.ask(x, x)
            self.assertLessEqual(len(m.trees) + len(m._previous), 3)
        for x in range(4):
            m.update(x, (False, x, x))
        self.assertFalse(m._previous)
        self.assertTrue(m.ask(0, 0).path)

    def test_differential_with_updates_and_tampering(self):
        rng = Random(5309)
        m, audit = RowFirst(), AdaptiveAudit()
        for i in range(250):
            base, start = m.tip, len(m.history)
            for _ in range(rng.randint(1, 5)):
                fact = None if rng.randrange(4) == 0 else (
                    rng.randrange(4) == 0, rng.randrange(8), rng.randrange(8))
                m.update(rng.randrange(32), fact)
            self.assertTrue(audit.advance(base, m.history[start:], m.tip))
            roots = range(8) if i % 3 else [rng.randrange(8)]
            claims = [((x, y), m.ask(x, y)) for x in roots for y in range(8)]
            self.assertTrue(verify_batch(m.history, m.tip, claims))
            self.assertTrue(audit.verify(m.tip, claims))
            q, a = rng.choice(claims)
            self.assertFalse(audit.verify(m.tip, [(q, replace(a, path=a.path+(0,)))]))
            self.assertFalse(audit.verify(base, claims))

    def test_fail_closed_after_wrong_tip(self):
        audit = AdaptiveAudit()
        self.assertFalse(audit.advance(bytes(32), [], b"x"*32))
        self.assertFalse(audit.verify(bytes(32), []))


class GraceTests(unittest.TestCase):
    def test_grace_and_invalidation_in_either_interval(self):
        for changed in (None, 1, 2):
            m = GraceRows()
            m.update(0, (False, 0, 1))
            m.update(1, (False, 1, 2))
            self.assertEqual(m.ask(0, 2).path, (1, 2))
            for i in (1, 2):
                if changed == i:
                    m.update(1, None)
                m.update(10, (False, 10, 11))
                if i == 1:
                    m.ask(10, 11)
            self.assertEqual(m.ask(0, 2).path, (1, 2) if changed is None else ())
            self.assertEqual(m.reused, int(changed is None))

    def test_three_groups_exceed_grace(self):
        m = GraceRows()
        for x in (0, 1, 2, 0):
            m.update(5, None)
            m.ask(x, 3)
        self.assertEqual((m.builds, m.reused), (4, 0))

    def test_small_budget_differential(self):
        rng = Random(194)
        audit = GraceAudit()
        ref = audit._reference
        ref.LIMIT = 5
        m = RowFirst()
        for _ in range(300):
            base, start = m.tip, len(m.history)
            for _ in range(rng.randint(1, 8)):
                fact = None if rng.randrange(5) == 0 else (
                    rng.randrange(4) == 0, rng.randrange(12), rng.randrange(12))
                m.update(rng.randrange(30), fact)
            self.assertTrue(audit.advance(base, m.history[start:], m.tip))
            for x in rng.sample(range(12), rng.randint(1, 8)):
                claims = [((x, y), m.ask(x, y)) for y in range(12)]
                self.assertTrue(audit.verify(m.tip, claims))
                tables = [ref.trees, ref._previous, ref._older]
                count = sum(map(len, tables))
                self.assertLessEqual(count, ref.LIMIT)
                self.assertEqual(count, len(set().union(*tables)))
