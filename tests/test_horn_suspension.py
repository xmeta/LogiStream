import itertools
import unittest

from reproduction.horn_budget_solver import Query, oracle, run


class SuspensionTests(unittest.TestCase):
    def test_all_two_atom_programs(self):
        bodies = ((), (0,), (1,), (0, 1))
        rules = tuple(itertools.product(range(2), bodies))
        for mask in range(1 << len(rules)):
            program = tuple(r for i, r in enumerate(rules) if mask & (1 << i))
            for facts, goal in itertools.product(bodies, range(2)):
                q = Query(frozenset(facts), program, goal)
                expected = "VERIFIED" if oracle(q) else "NONDERIVED"
                for route, short in (("suspended", False), ("suspended", True),
                                     ("goal_cut_or_indexed", True)):
                    self.assertEqual(run(q, route, 512, short_first=short)["status"],
                                     expected, (q, route, short))

    def test_resume_shared_waiters_and_withdraw_last_support(self):
        rules = ((0, (1, 2)), (1, (3, 3)), (1, (2,)), (2, (3,)),
                 (3, (1,)), (3, (4,)))
        for facts, expected in [({4}, "VERIFIED"), (set(), "NONDERIVED")]:
            q = Query(frozenset(facts), rules, 0)
            for short in (False, True):
                full = run(q, "suspended", 512, short_first=short)
                self.assertEqual(full["status"], expected)
                self.assertEqual(run(q, "suspended", full["used"], short_first=short), full)
                for cap in range(full["used"]):
                    out = run(q, "suspended", cap, short_first=short)
                    self.assertEqual((out["status"], out["used"]), ("UNKNOWN", cap))
                    self.assertEqual(sum(out[k] for k in ("index", "slice", "search", "check")), cap)
                self.assertEqual(out["stop"], "check")

    def test_deep_chain_with_back_edge(self):
        rules = tuple((i, (i + 1,)) for i in range(3000)) + ((3000, (0,)),)
        for suffix, expected in [((), "NONDERIVED"), (((3000, ()),), "VERIFIED")]:
            q = Query(frozenset(), rules + suffix, 0)
            self.assertEqual(run(q, "suspended", 50000)["status"], expected)

    def test_partition_overhead_and_early_success(self):
        q = Query(frozenset({1}), ((0, (2, 3)), (0, (1,))), 0)
        normal = run(q, "suspended", 100)
        short = run(q, "suspended", 100, short_first=True)
        # Both pay for the goal and two enqueues. Partitioning costs two
        # inspections but skips a dequeue and the first missing premise.
        self.assertEqual((normal["search"], short["search"]), (7, 7))
        with self.assertRaises(ValueError):
            run(q, "indexed", 100, short_first=True)
