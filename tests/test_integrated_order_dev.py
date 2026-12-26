"""#524 (refs #358): random operation order checked against a pure reference."""
from collections import Counter
import unittest

from reproduction.integrated_order_dev import (
    MUTATIONS, REASONS, SEEDS, STEPS, actions, detected, run)


class IntegratedOrderTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.outcomes, cls.reasons, cls.mismatches = Counter(), Counter(), []
        for seed in SEEDS:
            rows, mismatch, ref = run(seed)
            if mismatch:
                cls.mismatches.append(mismatch)
            cls.reasons.update(ref.reasons)
            cls.outcomes.update((action[0], observed[0]) for _, action, observed in rows)

    def test_fixed_seeds_match_reference(self):
        self.assertEqual(self.mismatches, [])
        self.assertEqual(sum(self.outcomes.values()), len(SEEDS) * STEPS)

    def test_declared_coverage(self):
        for reason in REASONS:
            self.assertGreaterEqual(self.reasons[reason], 1, reason)
        declared = (("deliver", "gap"), ("deliver", "duplicate"), ("deliver", "rejected"),
                    ("offer", "error:outstanding"), ("offer", "error:allowance"),
                    ("offer", "error:forwarded"), ("call", "CANCELLED"),
                    ("call", "STALE"), ("call", "UNKNOWN"))
        missing = [outcome for outcome in declared if self.outcomes[outcome] < 1]
        # Recorded shortfall of the confirmatory run (see the development note):
        # with a 60-visit ceiling no fixed trace exhausted the allowance.
        self.assertEqual(missing, [("offer", "error:allowance")])

    def test_allowance_refusal_post_hoc(self):
        """Added after the fixed run; not part of the declared seed set."""
        plan = [("correct",)]
        for _ in range(12):
            plan += [("offer", "spend", 5, "strict"), ("call", False, False), ("receive", 0)]
        plan += [("offer", "last", 1, "strict")]
        rows, mismatch, ref = run(0, plan=plan)
        self.assertIsNone(mismatch)
        self.assertEqual(rows[-1][2][:2], ("error:allowance", (60, 0, 0)))
        self.assertEqual(ref.reasons, ["not-published"] * 12)

    def test_each_removed_guard_is_noticed(self):
        for name in MUTATIONS:
            with self.subTest(name):
                self.assertTrue(any(detected(seed, name) for seed in SEEDS), name)

    def test_action_lists_are_pure_functions_of_the_seed(self):
        self.assertEqual(actions(SEEDS[0]), actions(SEEDS[0]))
        self.assertNotEqual(actions(SEEDS[0]), actions(SEEDS[1]))
        self.assertTrue(set(range(1, 201)).isdisjoint(SEEDS))


if __name__ == "__main__":
    unittest.main()
