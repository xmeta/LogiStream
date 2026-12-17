from copy import deepcopy
import unittest
from unittest.mock import patch

from logistream.core.ledger import GENESIS, Ledger, Record
from reproduction import aoe_ground_projection_dev as projection
from reproduction.aoe_fixed_plan_preflight_dev import FixedPlanHost, _compile


class FixedPlanTests(unittest.TestCase):
    def setUp(self):
        self.ledger = Ledger(":memory:")
        self.addCleanup(self.ledger.close)
        self.tip = self.ledger.append(GENESIS, (
            Record("parent(a,b)", "synthetic", 7),
            Record("parent(a,b)", "operator", 9, "ADMIT", 1),
        ))
        self.flow = projection.LocalGroundProjection(self.ledger, self.tip, 8)
        self.plan = {"schema": "ground-projection/1", "tip": self.tip, "epoch": 0,
                     "rule_visits": 3, "nodes": [
                         ["solve", "horn/56-v1", "fixed-query", "verified-proof", "readonly-local"],
                         ["project", "evidence/72-v1", "verified-proof", "support", "readonly-local"],
                     ], "edges": [["solve", "project"]]}

    def host(self, allowed=True, cap=20):
        return FixedPlanHost(self.flow, allowed=allowed, trusted_tip=self.tip,
                             trusted_epoch=0, max_visits=cap)

    def reject_without_work(self, host, plan):
        balance = self.flow._parent.balance()
        with patch.object(self.flow, "offer", wraps=self.flow.offer) as offer, \
             patch.object(self.flow, "call", wraps=self.flow.call) as call, \
             patch.object(self.flow, "receive", wraps=self.flow.receive) as receive, \
             patch.object(projection, "project", wraps=projection.project) as project:
            self.assertEqual(host.run(plan, "bad"), ("PLAN_REJECTED", None))
            for entry in (offer, call, receive, project):
                entry.assert_not_called()
        self.assertEqual(self.flow._parent.balance(), balance)

    def test_closed_plan_cannot_forge_capabilities_or_permission(self):
        changes = ({"allowed": True}, {"schema": "ground-projection/2"},
                   {"edges": [["solve", "project"], ["project", "solve"]]},
                   {"edges": [["project", "solve"]]}, {"edges": []},
                   {"edges": [["solve", "solve"]]}, {"edges": [["solve", "absent"]]},
                   {"epoch": False}, {"epoch": 1}, {"tip": GENESIS}, {"rule_visits": True},
                   {"rule_visits": -1}, {"rule_visits": 9}, {"nodes": tuple(self.plan["nodes"])})
        for extra in changes:
            with self.subTest(extra=extra):
                self.reject_without_work(self.host(), self.plan | extra)
        for index, value in ((1, "forged-provider"), (2, "support"),
                             (3, "unverified-proof"), (4, "publish")):
            bad = deepcopy(self.plan)
            bad["nodes"][0][index] = value
            self.reject_without_work(self.host(), bad)
        bad = deepcopy(self.plan)
        bad["nodes"][1][0] = "solve"
        self.reject_without_work(self.host(), bad)
        bad = deepcopy(self.plan)
        bad["nodes"][1][1:] = bad["nodes"][0][1:]
        self.reject_without_work(self.host(), bad)
        self.reject_without_work(self.host(allowed=False), self.plan)
        self.reject_without_work(self.host(cap=2), self.plan)
        self.assertEqual(self.ledger.read(self.tip)[0].version, 2)

    def test_same_tip_new_epoch_is_rejected_before_reservation(self):
        host = self.host()
        self.flow._co.restored(self.tip)
        self.reject_without_work(host, self.plan)

    def test_real_execution_and_native_budget_abstention(self):
        host = self.host()
        with patch.object(projection, "project", wraps=projection.project) as project:
            plan = deepcopy(self.plan)
            plan["nodes"][0][0], plan["nodes"][1][0] = "ground", "support_index"
            plan["nodes"].reverse()
            plan["edges"] = [["ground", "support_index"]]
            self.assertEqual(_compile(plan["nodes"], plan["edges"]), ("ground", "support_index"))
            status, result = host.run(plan, "normal")
            self.assertEqual(status, "PROJECTED")
            self.assertEqual(result["support"]["paths"], ((1,),))
            self.assertEqual(host.run(self.plan | {"rule_visits": 1}, "small"), ("UNKNOWN", None))
            project.assert_called_once()
        self.assertEqual(self.flow._parent.balance(), (3, 0, 5))
