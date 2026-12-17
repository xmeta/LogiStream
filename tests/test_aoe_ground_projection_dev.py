from dataclasses import replace
from fractions import Fraction
import unittest
from unittest.mock import patch

from logistream.core.ledger import GENESIS, RULES, Ledger, Record
from reproduction import aoe_ground_projection_dev as flow


EDGE = Record("parent(a,b)", "synthetic", 7)
ADMIT = Record("parent(a,b)", "operator", 9, "ADMIT", 1)


class GroundProjectionTests(unittest.TestCase):
    def owner(self, rows=(EDGE, ADMIT)):
        ledger = Ledger(":memory:")
        self.addCleanup(ledger.close)
        tip = ledger.append(GENESIS, rows) if rows else GENESIS
        return flow.LocalGroundProjection(ledger, tip, len(RULES) + 20)

    def produce(self, runner, name, allowance=3, cancel=False):
        key = runner.offer(name, allowance)
        return key, runner.call(key, cancel_after_run=cancel)

    def test_equal_foreign_and_forged_outcomes_do_not_invoke_project(self):
        a, b = self.owner(), self.owner()
        ka, ra = self.produce(a, "same")
        kb, rb = self.produce(b, "same")
        self.assertEqual(ra, rb)
        with patch.object(flow, "project", wraps=flow.project) as call:
            self.assertEqual(a.receive(ka, rb), ("MISBOUND", None))
            self.assertEqual(b.receive(kb, ra), ("MISBOUND", None))
            forged = replace(ra)
            self.assertEqual(ra, forged)
            self.assertIsNot(ra, forged)
            self.assertEqual(a.receive(ka, forged), ("MISBOUND", None))
            call.assert_not_called()
            status, result = a.receive(ka, ra)
            self.assertEqual(status, "PROJECTED")
            self.assertEqual(result["support"]["outer"], (Fraction(2, 5), Fraction(3, 5)))
            self.assertEqual(result["support"]["paths"], ((1,),))
            self.assertIs(call.call_args.args[0], a._ledger)
            self.assertIs(call.call_args.args[3][0], ra.published.answer)
            self.assertEqual(a.receive(ka, ra), ("DUPLICATE", None))
            call.assert_called_once()

    def test_same_tip_new_epoch_stops_old_delivery_then_fresh_can_project(self):
        a = self.owner()
        key, old = self.produce(a, "old")
        tip = a._co.tip
        a._co.restored(tip)
        self.assertEqual(a._co.tip, old.tip)
        self.assertNotEqual(a._co.epoch, old.epoch)
        with patch.object(flow, "project", wraps=flow.project) as call:
            self.assertEqual(a.receive(key, old), ("STALE", None))
            call.assert_not_called()
            self.assertEqual(a.receive(*self.produce(a, "fresh"))[0], "PROJECTED")
            call.assert_called_once()

    def test_nonpublished_native_outcomes_never_invoke_project(self):
        cases = ((self.owner(), "cancel", 3, True, "CANCELLED"),
                 (self.owner(), "budget", 1, False, "UNKNOWN"),
                 (self.owner(()), "absent", len(RULES), False, "NONDERIVED"))
        with patch.object(flow, "project", wraps=flow.project) as call:
            for a, req, cap, cancel, status in cases:
                with self.subTest(req=req):
                    key, out = self.produce(a, req, cap, cancel)
                    self.assertEqual(out.status, status)
                    self.assertEqual(a.receive(key, out), (status, None))
            call.assert_not_called()

    def test_post_handoff_current_binding_and_real_projection_refusal(self):
        for field, wrong in (("query", ("ancestor", "a", "c")), ("tip", GENESIS)):
            a = self.owner()
            key, out = self.produce(a, field)
            original = a._parent.receive
            def inconsistent(k, reply):
                state, pub = original(k, reply)
                return state, replace(pub, answer=replace(pub.answer, **{field: wrong}))
            with patch.object(a._parent, "receive", side_effect=inconsistent), \
                 patch.object(flow, "project", wraps=flow.project) as call:
                self.assertEqual(a.receive(key, out), ("UNKNOWN", None))
                call.assert_not_called()

        a = self.owner((replace(EDGE, acquired=8), ADMIT))
        with patch.object(flow, "project", wraps=flow.project) as call:
            key, out = self.produce(a, "estimate-out-of-scope")
            self.assertEqual(a.receive(key, out), ("UNKNOWN", None))
            call.assert_called_once()
            self.assertEqual(a.receive(key, out), ("DUPLICATE", None))
            call.assert_called_once()

    def test_only_explicit_ok_and_settlement_is_separate(self):
        for result in ({}, {"status": "UNEXPECTED"}, {"status": "UNKNOWN"}, None):
            with self.subTest(result=result):
                a = self.owner()
                key, out = self.produce(a, "bad-status")
                visits = dict(out.used)["rule_visits"]
                before = a._parent.balance()
                with patch.object(flow, "project", return_value=result) as call:
                    self.assertEqual(a.receive(key, out), ("UNKNOWN", None))
                    settled, held, available = a._parent.balance()
                    self.assertEqual((settled, held, available),
                                     (before[0] + visits, 0, before[2] + before[1] - visits))
                    self.assertEqual(a.receive(key, out), ("DUPLICATE", None))
                    self.assertEqual(a._parent.balance(), (settled, held, available))
                    call.assert_called_once()
