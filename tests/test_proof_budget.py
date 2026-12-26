from dataclasses import replace
from random import Random
from sys import getsizeof
import unittest
from unittest.mock import patch

from logistream.experiments.proof_budget import BudgetAudit, BudgetRows, payload_bytes
from logistream.experiments.reachability_audit import verify_batch
from logistream.experiments.reachability_shortcuts import RowFirst
from logistream.experiments.versioned_rows import SparseSupports


class ProofBudgetTests(unittest.TestCase):
    def test_budget_edges_and_bypass(self):
        for bad in (-1, True, 0.5):
            with self.assertRaises(ValueError):
                BudgetRows(bad)
        with self.assertRaises(ValueError):
            BudgetRows(32, policy="unknown")
        size = getsizeof({1: 1})
        for budget in (0, size-1, size, size+1):
            m = BudgetRows(budget)
            m.update(0, (False, 0, 1))
            for _ in range(3):
                self.assertEqual(m.ask(0, 1).path, (1,))
            self.assertEqual(m.used, size if budget >= size else 0)
            self.assertEqual(m.oversize, 0 if budget >= size else 3)
            self.assertEqual(m.builds, 1 if budget >= size else 3)

    def test_self_and_replacement(self):
        m = BudgetRows(8192)
        self.assertFalse(m.ask(0, 0).path)
        m.update(0, (False, 0, 1))
        m.update(1, (False, 1, 0))
        m.update(2, (False, 1, 0))
        self.assertEqual(m.ask(0, 0).path, (1, 2))
        m.update(1, None)
        self.assertEqual(m.ask(0, 0).path, (1, 3))
        m.update(2, (True, 0, 0))
        answer = m.ask(0, 0)
        self.assertEqual((answer.path, answer.objection), ((), 5))
        m.update(3, (False, 0, 0))
        self.assertEqual(m.ask(0, 0).path, (6,))

    def test_lru_and_gds_eviction(self):
        size = getsizeof({})
        lru = BudgetRows(2*size)
        for x in (1, 2, 1, 3):
            lru.ask(x, 0)
        self.assertEqual(list(lru.trees), [1, 3])
        gds = BudgetRows(2*size, policy="gds")
        with patch("logistream.experiments.proof_budget.perf_counter_ns",
                   side_effect=[0, 500, 500, 501, 501, 511]):
            for x in (1, 2, 3):
                gds.ask(x, 0)
        self.assertEqual(set(gds.trees), {1, 3})
        self.assertEqual(len(gds._prices), 2)
        self.assertEqual(gds.evictions, 1)

    def test_repeat_admission(self):
        m = BudgetRows(8192, policy="repeat")
        m.ask(0, 0)
        self.assertEqual(m.used, 0)
        m.ask(0, 0)
        self.assertEqual(m.used, getsizeof({}))

    def test_all_paths_and_exact_accounting(self):
        rng = Random(864)
        engines = [BudgetRows(1024, compact=compact, policy=policy)
                   for compact in (False, True) for policy in ("lru", "gds", "repeat")]
        ref = SparseSupports()
        for _ in range(150):
            slot = rng.randrange(20)
            fact = None if rng.randrange(4) == 0 else (
                rng.randrange(5) == 0, rng.randrange(6), rng.randrange(6))
            for m in [ref, *engines]:
                m.update(slot, fact)
            for x in range(6):
                for y in range(6):
                    expected = ref.ask(x, y)
                    for m in engines:
                        self.assertEqual(m.ask(x, y), expected)
            for m in engines:
                actual = sum(payload_bytes(e.paths, m.compact) for e in m.trees.values())
                self.assertEqual(m.used, actual)
                self.assertLessEqual(m.peak, m.budget)
                if m.strategy == "gds":
                    self.assertEqual(m._prices, sorted((e.priority, k) for k, e in m.trees.items()))

    def test_verifier_rejects_forged_paths(self):
        m, audit = RowFirst(), BudgetAudit(8192)
        for x in range(64):
            m.update(x, (False, x, x+1))
        self.assertTrue(audit.advance(bytes(32), m.history, m.tip))
        q = (0, 64)
        a = m.ask(*q)
        self.assertTrue(verify_batch(m.history, m.tip, [(q, a)]))
        self.assertTrue(audit.verify(m.tip, [(q, a)]))
        for path in ((), a.path[:-1], a.path[::-1], (True, *a.path[1:])):
            self.assertFalse(audit.verify(m.tip, [(q, replace(a, path=path))]))
        self.assertFalse(audit.verify(bytes(32), [(q, a)]))
        self.assertFalse(audit.advance(m.tip, [b"["], m.tip))
        self.assertFalse(audit.verify(m.tip, [(q, a)]))


class PrefixTests(unittest.TestCase):
    def test_cached_prefix_and_cycle(self):
        from logistream.experiments.proof_budget import PrefixRows
        m = PrefixRows(8192)
        for x in range(8):
            m.update(x, (False, x, (x+1) % 8))
        self.assertEqual(m.ask(0, 3).path, (1, 2, 3))
        self.assertEqual(m.ask(0, 0).path, tuple(range(1, 9)))
        self.assertEqual(m.ask(0, 7).path, tuple(range(1, 8)))
        used = m.used
        self.assertEqual(m.ask(0, 0).path, tuple(range(1, 9)))
        self.assertEqual(m.used, used)
        m.update(1, (False, 1, 2))
        self.assertEqual(m.ask(0, 3).path, (1, 9, 3))

    def test_reconstruction_under_pressure(self):
        from logistream.experiments.proof_budget import PrefixRows
        rng = Random(209)
        ref = SparseSupports()
        models = [PrefixRows(n) for n in (0, 224, 900, 65536)]
        for _ in range(100):
            slot = rng.randrange(24)
            fact = None if rng.randrange(5) == 0 else (
                rng.randrange(5) == 0, rng.randrange(7), rng.randrange(7))
            for m in [ref, *models]:
                m.update(slot, fact)
            for x in range(7):
                for y in rng.sample(range(7), 7):
                    answer = ref.ask(x, y)
                    for m in models:
                        self.assertEqual(m.ask(x, y), answer)
                        self.assertLessEqual(m.used, m.budget)
            for m in models:
                actual = sum(getsizeof(e.paths) + sum(getsizeof(v) for v in e.paths.values()
                                                      if type(v) is tuple)
                             for e in m.trees.values())
                self.assertEqual(actual, m.used)
