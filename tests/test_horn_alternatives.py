from itertools import product
import json
from pathlib import Path
import unittest

from reproduction.horn_alternatives import A, B, RULES, Alternatives, trial, CASES
from reproduction.horn_budget_solver import Query, oracle
from reproduction.horn_original_check import check_original


class AlternativeTests(unittest.TestCase):
    def test_switch_and_withdrawal(self):
        cache = Alternatives(RULES, 8, 2)
        for facts, hit in ((A, False), (B, False), (A, True), (B, True)):
            status, _, _, reused = cache.ask(facts, 256)
            self.assertEqual((status, reused), ("VERIFIED", hit))
        self.assertEqual(cache.ask((), 256)[0], "NONDERIVED")
        self.assertEqual(cache.ask((0, 1, 2, 3), 256)[0], "NONDERIVED")

    def test_all_fact_subsets_and_caps(self):
        for capacity in range(3):
            cache = Alternatives(RULES, 8, capacity)
            for mask in product((0, 1), repeat=6):
                facts = frozenset(i for i, flag in enumerate(mask) if flag)
                q = Query(facts, RULES, 8)
                expected = "VERIFIED" if oracle(q) else "NONDERIVED"
                for cap in (0, 1, 7, 64, 256):
                    status, cert, used, _ = cache.ask(facts, cap)
                    self.assertLessEqual(used, cap)
                    self.assertLessEqual(len(cache.proofs), capacity)
                    if status == "UNKNOWN":
                        self.assertIsNone(cert)
                        self.assertLess(cap, 256)
                    else:
                        self.assertEqual(status, expected)
                        self.assertEqual(check_original(q, oracle(q), cert, cap)[0], status)

    def test_tight_budget_regression(self):
        self.assertEqual(trial(CASES["withdraw"], 0, 64)["UNKNOWN"], 0)
        self.assertEqual(trial(CASES["withdraw"], 2, 64)["UNKNOWN"], 32)

    def test_invalid_and_empty_proofs(self):
        cache = Alternatives(RULES, 8, 2)
        cache.proofs.append((999,))
        self.assertEqual(cache.ask((), 256)[0], "NONDERIVED")
        self.assertEqual(cache.ask((8,), 256)[0], "VERIFIED")
        self.assertEqual(cache.ask((), 256)[0], "NONDERIVED")

    def test_saved_results_are_recomputed(self):
        path = Path(__file__).resolve().parents[1] / "results/horn-alternatives-dev.jsonl"
        saved = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
        self.assertEqual(saved, [dict(case=name, cap=cap, capacity=capacity, **trial(pattern, capacity, cap))
                                 for name, pattern in CASES.items() for cap in (64, 256) for capacity in (0, 1, 2)])

    def test_three_bases_defeat_two_kept_proofs(self):
        pattern = (A, (9,), B)
        self.assertEqual([(t["ticks"], t["hits"]) for t in (trial(pattern, c, 256) for c in (0, 2, 3))],
                         [(3936, 0), (4503, 0), (1217, 93)])
