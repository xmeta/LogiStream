"""gkr-current-correctness-v1: fixed public UTC cases, no timing or historical receipt."""
import unittest

from reproduction import gkr_correction_routes_dev as routes

PLAN = (
    (1, "A", 2, 1), (1, "B", 2, 1), (1, "C", 2, 1),
    (2, "A", 2, 2), (2, "B", 2, 2), (2, "C", 2, 2),
    (3, "A", 2, 3), (3, "B", 2, 3), (3, "C", 2, 3),
    (4, "A", 2, 4), (4, "B", 2, 4), (4, "C", 2, 4),
    (5, "A", 2, 5), (5, "B", 2, 5), (5, "C", 2, 5),
    (2, "A", 2, 1), (5, "A", 2, 2), (5, "B", 2, 3),
    (3, "B", 1, 3), (3, "B", 3, 3),
)
# routes.run emits by published prefix, preserving order within each prefix.
EXPECTED_BY_CASE = (25, None, 35, 26, None, 35, 26, 25, 35, 26, None, 35,
                    None, None, None, 25, 26, 25, None, None)
ORDER = sorted(range(len(PLAN)), key=lambda i: PLAN[i][0])
EXPECTED = tuple(("UNKNOWN" if EXPECTED_BY_CASE[i] is None else "VALUE",
                  EXPECTED_BY_CASE[i]) for i in ORDER)


class CurrentCorrectness(unittest.TestCase):
    def check_answers(self, answers):
        self.assertEqual(tuple((a["status"], a["value"]) for a in answers), EXPECTED)
        for i in (3, 6, 9, 16):
            a = answers[ORDER.index(i)]
            self.assertIn("fixed", a["deps"])
            self.assertIn("audit-A", a["sources"])
            self.assertNotIn("initial", a["sources"])

    def test_all_routes_against_fixed_plan(self):
        self.assertEqual(tuple(row[:4] for row in routes.CASES), PLAN)
        self.assertEqual(routes.ROUTES, ("direct", "full", "limited", "lazy"))
        baseline = None
        for route in ("direct", "full", "limited", "lazy"):
            with self.subTest(route=route):
                answers, trace = routes.run(route)
                self.check_answers(answers)
                observed = tuple((j, who) for j, entry in enumerate(trace, 1) for who, _ in entry["reads"])
                self.assertEqual(observed, tuple(PLAN[i][:2] for i in ORDER))
                if baseline is None:
                    baseline = answers
                else:
                    self.assertEqual(answers, baseline)

    def test_same_value_stale_origin_and_missing_answer_fail(self):
        answers, _ = routes.run("direct")
        offset = ORDER.index(3)
        changed = answers.copy()
        changed[offset] = dict(answers[offset], sources=("spec", "initial"))
        with self.assertRaises(AssertionError):
            self.check_answers(changed)
        with self.assertRaises(AssertionError):
            self.check_answers(answers[:-1])
