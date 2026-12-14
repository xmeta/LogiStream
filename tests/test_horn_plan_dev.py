"""Independent full-rule certificate checks are outside the paired meter."""
from collections import Counter
import unittest
from unittest.mock import patch

from reproduction.horn_plan_dev import CAPS, fixtures, report, solve, verify


class PlanTests(unittest.TestCase):
    def test_all_fixed_outputs(self):
        checked = Counter()

        def audit(q, producers, yes, cert, meter):
            ok = verify(q, producers, yes, cert, meter)
            if yes:
                reached = set(q.facts)
                for i in cert:
                    head, body = q.rules[i]
                    self.assertTrue(set(body) <= reached)
                    reached.add(head)
                self.assertIn(q.goal, reached)
            else:
                self.assertIn(q.goal, cert)
                self.assertTrue(cert.isdisjoint(q.facts))
                for head, body in q.rules:
                    if head in cert:
                        self.assertTrue(cert.intersection(body))
            checked[yes] += 1
            return ok

        with patch("reproduction.horn_plan_dev.verify", audit):
            rows = report()
        self.assertEqual(len(rows), 144)
        self.assertEqual(len({(r["key"], r["cap"]) for r in rows}), 144)
        observed = Counter()
        for row in rows:
            runs = row["runs"]
            self.assertEqual(runs["B"]["costs"]["estimate"], runs["C"]["costs"]["estimate"])
            for name, result in runs.items():
                self.assertEqual(result["costs"]["output"], 1)
                if result["status"] != "UNKNOWN":
                    observed[row["cap"], name] += 1
                    checked[result["status"] == "VERIFIED"] -= 1
        self.assertEqual(dict(checked), {True: 0, False: 0})
        self.assertEqual([tuple(observed[c, k] for k in "ABC") for c in CAPS],
                         [(3, 2, 2), (5, 4, 4), (6, 5, 6), (12, 12, 12)] + [(18, 18, 18)]*4)

    def test_phase_change_is_not_a_decision(self):
        queries = dict(fixtures())
        for width, cap in ((16, 64), (32, 96)):
            q = queries[f"fork-{width}-0"]
            self.assertEqual([solve(q, k, cap)["stop"] for k in "ABC"], ["search", "search", "check"])
            reverse = queries[f"fork-{width}-1"]
            self.assertEqual([solve(reverse, k, cap)["stop"] for k in "ABC"], ["", "check", "check"])
            self.assertEqual(solve(q, "C", 1)["status"], "UNKNOWN")

    def test_exploratory_integer_sensitivity(self):
        # Post hoc only. Do not pool with the eight original caps.
        pairs = Counter((r["runs"]["A"]["status"] == "UNKNOWN",
                         r["runs"]["C"]["status"] == "UNKNOWN")
                        for r in report(range(1, 193)))
        self.assertEqual((pairs[True, False], pairs[False, True]), (34, 87))
