"""Single fixed-cap development witness for #205, using the existing engine."""
import unittest

from reproduction.horn_budget_solver import Query
from reproduction.horn_ordering_dev import run_score_receipt


class EqualCapStageBoundary(unittest.TestCase):
    def test_scoring_and_order_can_change_different_stop_stages(self):
        # All three bodies have arity one. In canonical order, a fact
        # immediately proves the goal. Reversal first requests a derived child.
        q = Query(frozenset({1, 3}), ((0, (1,)), (0, (2,)), (2, (3,))), 0)
        cap = 27  # 3 index + 10 synthetic score + 9 order + 5 canonical search.
        result = {mode: run_score_receipt(q, cap, mode=mode)
                  for mode in ("no_score", "ignore", "apply")}
        for mode, expected in {
            "no_score": ("VERIFIED", "", (0,), 0, 0, 5),
            "ignore": ("UNKNOWN", "check", None, 10, 9, 5),
            "apply": ("UNKNOWN", "search", None, 10, 9, 5),
        }.items():
            with self.subTest(mode=mode):
                row = result[mode]
                self.assertEqual(tuple(row[k] for k in (
                    "status", "stop", "evidence", "score", "order", "search")), expected)
                self.assertEqual(row["used"], sum(row[k] for k in (
                    "index", "slice", "score", "order", "search", "check",
                    "original_check", "export")))
                self.assertLessEqual(row["used"], cap)
                if mode == "no_score":
                    self.assertGreater(row["original_check"], 0)
                else:
                    self.assertEqual((row["used"], row["check"], row["original_check"],
                                      row["export"]), (cap, 0, 0, 0))


if __name__ == "__main__":
    unittest.main()
