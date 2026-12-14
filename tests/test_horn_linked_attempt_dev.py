from dataclasses import replace
import unittest
from unittest.mock import patch

from logistream.core.proof_tasks import fingerprint
from logistream.core.semantic_core import Snapshot
from reproduction import horn_linked_attempt_dev as dev


GOAL = ("ancestor", "a", "b")
P = ("parent", "a", "b")
MISSING = ("parent", "b", "a")
ORDERED = ((GOAL, (P,)), (GOAL, (MISSING,)))


def case(facts, rules, goal=GOAL, version=0):
    return dev.Case(Snapshot(version, frozenset(facts), rules), goal)


def plan(cap, *, rules=ORDERED, facts=(P,), paid=False):
    return dev.Trial((case((P,), ()), case((P, GOAL), ()),
                      case(facts, rules), case((P, GOAL), rules)), cap, paid)


class LinkedHornDevelopmentTests(unittest.TestCase):
    def test_preregistered_four_layers_real_arms_and_guided_cut(self):
        trial = plan(80, facts=())
        with patch.object(dev, "run_horn_original_arm", wraps=dev.run_horn_original_arm) as direct, \
                patch.object(dev, "run_fixed_guidance_original",
                             wraps=dev.run_fixed_guidance_original) as guided:
            rows = trial.start().run()
        self.assertEqual(direct.call_count, 15)
        guided.assert_called_once_with(trial.cases[2].snapshot, GOAL, 80,
                                       fixed_scores=(0, 0), verify_negative=True)
        self.assertEqual(tuple(r.calls[0].route for r in rows),
                         ("whole", "cone", "suspended", dev.PRE_SCORE) * 2
                         + ("whole", "cone", "suspended", dev.GUIDED)
                         + ("whole", "cone", "suspended", dev.PRE_SCORE))
        for cell, expected in enumerate(("NONDERIVED", "VERIFIED", "NONDERIVED", "VERIFIED")):
            self.assertEqual([r.result.status for r in rows[cell * 4:cell * 4 + 4]], [expected] * 4)
        self.assertEqual(rows[11].result.certificate, frozenset({GOAL, P, MISSING}))
        self.assertGreater(rows[11].result.cut, 0)
        self.assertGreater(rows[11].result.check, 0)

    def test_plan_and_report_fail_closed_on_omission_or_reorder(self):
        trial = plan(60)
        a, b, c, d = trial.cases
        for missing_or_wrong in ((a, b, c), (b, a, c, d), (a, b, d, d)):
            with self.subTest(cases=missing_or_wrong), self.assertRaises(ValueError):
                replace(trial, cases=missing_or_wrong)
        live = trial.start()
        rows = live.run()
        for bad in (rows[:-4], rows[:-1] + (rows[0],), rows[4:] + rows[:4]):
            with self.assertRaises(ValueError):
                live.verify(bad)

    def test_rule_order_changes_real_d_outcome_and_cannot_be_added_afterward(self):
        early, late = plan(14), plan(14, rules=ORDERED[::-1])
        e, l = early.cases[2], late.cases[2]
        self.assertEqual(fingerprint(e.snapshot, GOAL), fingerprint(l.snapshot, GOAL))
        attempt = early.start()
        rows = attempt.run()
        self.assertEqual(rows[10].result.status, "VERIFIED")
        # Same token, same label/corpus key and same goal, but the actual
        # reordered call was run under different original rule occurrences.
        wrong = attempt._call(l, "suspended", 14)
        self.assertEqual(wrong.result.status, "UNKNOWN")
        with self.assertRaises(ValueError):
            attempt.verify(rows[:10] + (replace(rows[10], calls=(wrong,)),) + rows[11:])

    def test_stale_trial_and_other_real_call_bindings_are_refused(self):
        trial = plan(80)
        prior, live = trial.start(), trial.start()
        old, rows = prior.run(), live.run()
        with self.assertRaises(ValueError):
            live.run()
        with self.assertRaises(ValueError):
            live.verify(old)
        for wrong in (
                prior._call(trial.cases[2], "whole", 80),
                live._call(case((P,), ORDERED, version=1), "whole", 80),
                live._call(case((P,), ORDERED, goal=MISSING), "whole", 80),
                live._call(trial.cases[2], "cone", 80),
                live._call(trial.cases[2], "whole", 79),
                replace(live, plan=plan(80, paid=True))._call(trial.cases[2], "whole", 80)):
            with self.subTest(route=wrong.route, cap=wrong.cap), self.assertRaises(ValueError):
                live.verify(rows[:8] + (replace(rows[8], calls=(wrong,)),) + rows[9:])

    def test_paid_abstention_has_real_spend_no_reset_or_omission(self):
        trial = plan(32, paid=True)
        attempt = trial.start()
        rows = attempt.run()
        row = rows[11]
        first, fallback = row.calls
        self.assertEqual((first.result.stop, first.result.used, fallback.cap,
                          fallback.result.status, row.result.certificate),
                         ("nonfinite scores", 18, 14, "UNKNOWN", None))
        self.assertGreater(first.result.score, 0)
        self.assertEqual(first.result.used + fallback.result.used, trial.cap)
        # Reset actually returns a proof; neither its launch cap nor omission
        # of the paid attempt is allowed in a comparable result.
        reset = attempt._call(trial.cases[2], dev.FALLBACK, trial.cap)
        self.assertEqual((reset.result.status, reset.result.used), ("VERIFIED", 15))
        for calls in ((first, reset), (first,), (reset,)):
            with self.assertRaises(ValueError):
                attempt.verify(rows[:11] + (replace(row, calls=calls),) + rows[12:])
        self.assertEqual(plan(33, paid=True).start().run()[11].result.status, "VERIFIED")
        self.assertEqual(len(plan(2, paid=True).start().run()[11].calls), 1)

    def test_cap_reset_rejected_even_when_status_cost_and_evidence_match(self):
        attempt = plan(80, paid=True).start()
        rows = attempt.run()
        row = rows[11]
        first, residual = row.calls
        reset = attempt._call(attempt.plan.cases[2], dev.FALLBACK, 80)
        self.assertEqual(reset.result, residual.result)
        self.assertLess(first.result.used + reset.result.used, 80)
        with self.assertRaises(ValueError):
            attempt.verify(rows[:11] + (replace(row, calls=(first, reset)),) + rows[12:])
