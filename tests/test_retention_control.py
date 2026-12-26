from dataclasses import replace
from random import Random
import unittest

from logistream.experiments.reachability_audit import verify_batch
from logistream.experiments.reachability_shortcuts import RowFirst
from logistream.experiments.retention_control import ControlledAudit, ControlledRows


class RetentionControlTests(unittest.TestCase):
    def test_causal_lag_and_unseen_period(self):
        for period in (1, 2, 3, 4):
            m = ControlledRows()
            for i in range(16):
                m.update(0, None)
                # Decision is available before asking this generation's query.
                expected = period if period <= 3 and i > period else 0
                self.assertEqual(m.horizon, expected)
                m.ask(i % period, 99)
            self.assertEqual(m.reused, 16 - 2 * period if period <= 3 else 0)

    def test_work_threshold(self):
        # One returning root among eight covers at least a quarter of the
        # observed work only if its row has two or more reachable vertices.
        for n in (0, 1, 2):
            m = ControlledRows()
            for i in range(n):
                m.update(i, (False, i, i+1))
            m.ask(0, 10)
            m.update(99, None)
            for x in [0, *range(10, 17)]:
                m.ask(x, 10)
            m.update(99, None)
            self.assertEqual(m.horizon, int(n == 2))

    def test_switch_to_flush_and_back(self):
        m = ControlledRows()
        horizons = []
        for root in [1, 1, 1, 2, 3, 4, 4, 4]:
            m.update(0, None)
            horizons.append(m.horizon)
            m.ask(root, 5)
        self.assertEqual(horizons, [0, 0, 1, 1, 0, 0, 0, 1])

    def test_changes_across_three_generations(self):
        for position in range(7, 10):
            m = ControlledRows()
            m.update(0, (False, 0, 1))
            m.update(1, (False, 1, 2))
            for i in range(10):
                if i == position:
                    m.update(1, None)
                    m.update(2, (False, 1, 2))
                m.update(3, (True, 0, 2))
                a = m.ask(i % 3, 2)
            self.assertEqual(m.horizon, 3)
            self.assertEqual(a.path, (1, position+4))
            self.assertEqual(a.objection, len(m.history))

    def test_empty_row_and_dirty_overflow(self):
        m = ControlledRows()
        m.LIMIT = 2
        m.ask(0, 1)
        m.update(0, None)
        m.ask(0, 1)
        for x in range(3):
            m.update(x, (False, x, x+1))
        self.assertEqual(m._size, 0)
        self.assertEqual(m.ask(0, 3).path, (2, 3, 4))
        self.assertEqual(m.reused, 0)

    def test_replay_and_bounded_state(self):
        rng = Random(574)
        audit, producer = ControlledAudit(), RowFirst()
        ref = audit._reference
        ref.LIMIT = 7
        for i in range(240):
            start, base = len(producer.history), producer.tip
            for _ in range(rng.randint(1, 4)):
                fact = None if rng.randrange(5) == 0 else (
                    rng.randrange(4) == 0, rng.randrange(10), rng.randrange(10))
                producer.update(rng.randrange(28), fact)
            tip = producer.tip
            self.assertTrue(audit.advance(base, producer.history[start:], tip))
            roots = rng.sample(range(10), rng.randint(1, 10))
            claims = [((x, y), producer.ask(x, y)) for x in roots for y in range(10)]
            self.assertTrue(verify_batch(producer.history, tip, claims))
            self.assertTrue(audit.verify(tip, claims))
            q, a = rng.choice(claims)
            self.assertFalse(audit.verify(tip, [(q, replace(a, path=a.path+(0,)))]))
            self.assertFalse(audit.verify(base, claims))
            caches = [ref.trees] + [rows for rows, _ in ref._past]
            self.assertEqual(ref._size, sum(map(len, caches)))
            self.assertEqual(ref._size, len(set().union(*caches)))
            self.assertLessEqual(ref._size, ref.LIMIT)
            self.assertEqual(ref._work, sum(1 + len(p) for p in ref.trees.values()))
        self.assertFalse(audit.advance(producer.tip, [b"["], producer.tip))
        self.assertFalse(audit.verify(producer.tip, []))

    def test_weighting_and_support_churn(self):
        from reproduction.retention_probe import CountOnly, probe

        self.assertEqual(probe(CountOnly)["chain_builds"], 48)
        self.assertEqual(probe(ControlledRows)["chain_builds"], 2)
        self.assertEqual(probe(ControlledRows, replace=True)["reuses"], 0)
        self.assertEqual(probe(ControlledRows, period=4)["reuses"], 0)
