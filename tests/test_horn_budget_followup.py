import unittest
from reproduction.horn_budget_solver import MAX_GOAL_DEPTH, Query, oracle, run

class CycleFallbackTests(unittest.TestCase):
    def exercise(self, q, expected):
        self.assertEqual(oracle(q), expected == "VERIFIED")
        default = run(q, "goal_cut", 100)
        self.assertEqual(default["status"], "UNKNOWN")
        self.assertEqual(default["stop"], "unsupported_cycle")
        fallback = run(q, "goal_cut_or_indexed", 100)
        self.assertEqual(fallback["status"], expected)
        self.assertEqual(fallback["action"], "cycle_restart")
        indexed = run(q, "indexed", 100)
        self.assertEqual(fallback["index"], indexed["index"])
        self.assertEqual(fallback["search"], default["search"] + indexed["search"])
        self.assertEqual(fallback["used"], indexed["used"] + default["search"])
        full = run(q, "goal_cut_or_indexed", fallback["used"])
        self.assertEqual(full, fallback)
        last = run(q, "goal_cut_or_indexed", fallback["used"] - 1)
        self.assertEqual((last["status"], last["stop"]), ("UNKNOWN", "check"))
        for cap in range(fallback["used"]):
            short = run(q, "goal_cut_or_indexed", cap)
            self.assertLessEqual(short["used"], cap)
            self.assertEqual(short["status"], "UNKNOWN")

    def test_unseeded_cycle_has_checked_cut(self):
        self.exercise(Query(frozenset(), ((0, (1,)), (1, (0,))), 0), "NONDERIVED")

    def test_cycle_with_later_alternative_is_not_a_negative(self):
        self.exercise(Query(frozenset({2}), ((0, (1,)), (1, (0,)), (0, (2,))), 0), "VERIFIED")

    def test_deep_acyclic_goal_abstains_without_claiming_a_cycle(self):
        def chain(n):
            return Query(frozenset({n}), tuple((i, (i + 1,)) for i in range(n)), 0)

        for route in ("goal_cut", "goal_cut_or_indexed"):
            at_limit = run(chain(MAX_GOAL_DEPTH), route, 8192)
            self.assertEqual(at_limit["status"], "VERIFIED")
            for n in (MAX_GOAL_DEPTH + 1, 500):
                q = chain(n)
                deep = run(q, route, 8192)
                self.assertEqual((deep["status"], deep["stop"]), ("UNKNOWN", "unsupported_depth"))
                self.assertEqual(deep["action"], "none")
                self.assertLess(deep["used"], 8192)
                self.assertEqual(run(q, "indexed", 8192)["status"], "VERIFIED")

    def test_no_cycle_routes_agree(self):
        q = Query(frozenset({1, 2}), ((0, (1,2)),), 0)
        for route in ("indexed", "slice_resume", "goal_cut", "goal_cut_or_indexed"):
            self.assertEqual(run(q,route,100)["status"], "VERIFIED")

if __name__ == "__main__":
    unittest.main()
