import random
import unittest
from dataclasses import replace

from logistream.experiments.reachability_shortcuts import Gate
from logistream.experiments.versioned_rows import SparseSupports
from reproduction.reachability_shortcuts import benchmark
from reproduction.release_delta import FACTORIES


class ShortcutTests(unittest.TestCase):
    def test_duplicate_withdrawal_and_objection(self):
        m = Gate()
        m.update(0, (True, 1, 2))
        self.assertEqual(m.ask(1, 2).objection, 1)
        self.assertEqual(m.empty, 1)
        m.update(1, (False, 1, 2))
        m.update(2, (False, 1, 2))
        old = m.ask(1, 2)
        self.assertEqual(old.path, (2,))
        m.update(1, None)
        current = m.ask(1, 2)
        self.assertEqual((current.path, current.objection), ((3,), 1))
        self.assertEqual(m.builds, 0)
        self.assertEqual(m.direct, 2)
        self.assertFalse(m.check_evidence(old, old.query))
        self.assertFalse(m.check_evidence(replace(current, path=()), current.query))
        m.update(2, None)
        self.assertEqual(m.incoming, {})
        self.assertEqual(m.ask(1, 2).path, ())

    def test_positive_length_and_fallback(self):
        m = Gate()
        self.assertEqual(m.ask(1, 1).path, ())
        m.update(0, (False, 1, 2))
        self.assertEqual(m.ask(3, 2).path, ())
        self.assertEqual(m.builds, 1)
        m.update(1, (False, 2, 1))
        self.assertEqual(m.ask(1, 1).path, (1, 2))
        m.update(1, (False, 1, 1))
        self.assertEqual(m.ask(1, 1).path, (3,))

    def test_differential(self):
        rng = random.Random(923)
        m, ref = Gate(), SparseSupports()
        for _ in range(500):
            slot = rng.randrange(24)
            fact = None if rng.randrange(4) == 0 else (
                rng.randrange(4) == 0, rng.randrange(6), rng.randrange(6))
            m.update(slot, fact)
            ref.update(slot, fact)
            for x in range(6):
                for y in range(6):
                    self.assertEqual(m.ask(x, y), ref.ask(x, y))

    def test_independent_replay_detects_corrupted_count(self):
        m, ref = Gate(), SparseSupports()
        for i, fact in [(0, (False, 0, 1)), (1, (False, 1, 2)), (2, (True, 0, 2)),
                        (3, (False, 1, 2)), (1, None), (4, (False, 2, 0))]:
            m.update(i, fact)
            ref.update(i, fact)
        del m.incoming[2]  # Deliberately violate the single-writer contract.
        bad = m.ask(0, 2)
        self.assertFalse(bad.path)
        self.assertFalse(ref.check_evidence(bad, bad.query))

    def test_replay_does_not_register_experiment_globally(self):
        for bulk in (True, False):
            result = benchmark(([0, 1], {(0, 1)}), ([0, 1], {(1, 0)}), 812, bulk)
            self.assertEqual(result["questions"], 64)
            self.assertEqual(set(result["runs_ns"]), {"shared", "sparse", "gate"})
        self.assertNotIn("gate", FACTORIES)

    def test_archived_trials(self):
        import json
        from pathlib import Path
        from reproduction.summarize_shortcuts import summarize

        path = Path(__file__).resolve().parents[1] / "results/reachability-shortcuts-dev/runs.jsonl"
        rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
        summary = list(summarize(rows))
        self.assertEqual(sum(r["questions"] for r in summary), 236544)
        self.assertEqual(sum(r["shortcuts"] for r in summary), 168926)
        self.assertEqual(sum(r["positive"] for r in summary), 5799)
        with self.assertRaises(ValueError):
            list(summarize(rows[:-1] + rows[:1]))
