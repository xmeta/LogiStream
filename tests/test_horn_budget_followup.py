import unittest
from reproduction.horn_budget_solver import Query, oracle, run

class CycleFallbackTests(unittest.TestCase):
    def exercise(self, q, expected):
        self.assertEqual(oracle(q), expected == "VERIFIED")
        default = run(q, "goal_cut", 100)
        self.assertEqual(default["status"], "UNKNOWN")
        self.assertEqual(default["stop"], "unsupported_cycle")
        fallback = run(q, "goal_cut_or_indexed", 100)
        self.assertEqual(fallback["status"], expected)
        self.assertEqual(fallback["action"], "cycle_restart")
        self.assertGreater(fallback["search"], default["search"])
        for cap in range(fallback["used"]):
            short = run(q, "goal_cut_or_indexed", cap)
            self.assertLessEqual(short["used"], cap)
            self.assertEqual(short["status"], "UNKNOWN")

    def test_unseeded_cycle_has_checked_cut(self):
        self.exercise(Query(frozenset(), ((0, (1,)), (1, (0,))), 0), "NONDERIVED")

    def test_cycle_with_later_alternative_is_not_a_negative(self):
        self.exercise(Query(frozenset({2}), ((0, (1,)), (1, (0,)), (0, (2,))), 0), "VERIFIED")

    def test_no_cycle_routes_agree(self):
        q = Query(frozenset({1, 2}), ((0, (1,2)),), 0)
        for route in ("indexed", "slice_resume", "goal_cut", "goal_cut_or_indexed"):
            self.assertEqual(run(q,route,100)["status"], "VERIFIED")

if __name__ == "__main__":
    unittest.main()
