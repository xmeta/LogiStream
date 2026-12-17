"""A test-only permission clock around the real closed plan and its receiver."""
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from logistream.core.ledger import GENESIS, Ledger, Record
from reproduction import aoe_ground_projection_dev as projection
from reproduction.aoe_fixed_plan_preflight_dev import FixedPlanHost


class PermissionReceiptTest(TestCase):
    def test_receipt_and_new_reservation_use_distinct_checks(self):
        for transitions in ((), ((True, 1),), ((False, 1),), ((False, 1), (True, 1))):
            with self.subTest(transitions=transitions), TemporaryDirectory() as d:
                ledger = Ledger(Path(d) / "synthetic.sqlite")
                try:
                    self.trace(ledger, transitions)
                finally:
                    ledger.close()

    def trace(self, ledger, transitions):
        tip = ledger.append(GENESIS, (
            Record("parent(a,b)", "synthetic", 7),
            Record("parent(a,b)", "operator", 9, "ADMIT", 1),
        ))
        flow = projection.LocalGroundProjection(ledger, tip, 8)
        plan = {"schema": "ground-projection/1", "tip": tip, "epoch": 0,
                "rule_visits": 4, "nodes": [
                    ["solve", "horn/56-v1", "fixed-query", "verified-proof", "readonly-local"],
                    ["project", "evidence/72-v1", "verified-proof", "support", "readonly-local"]],
                "edges": [["solve", "project"]]}
        generation, allowed, cap = 0, True, 4
        revoked = any(not permit for permit, _ in transitions)
        balance = flow._parent.balance
        actual_receive = flow.receive
        captured = []
        self.assertEqual(balance(), (0, 0, 8))

        def host():
            return FixedPlanHost(flow, allowed=allowed, trusted_tip=tip,
                                 trusted_epoch=0, max_visits=cap)

        def receive_at_boundary(key, reply):
            nonlocal generation, allowed, cap
            self.assertEqual((reply.status, dict(reply.used)["rule_visits"]), ("PUBLISHED", 2))
            self.assertEqual(balance(), (0, 4, 4))
            for current_permission, cap in transitions:
                if current_permission != allowed:
                    generation += 1
                allowed = current_permission
                self.assertEqual(balance(), (0, 4, 4))
            if generation != 0 or not allowed:
                flow._parent.retire(key)
                self.assertEqual(balance(), (0, 4, 4))
            captured.append((key, reply))
            return actual_receive(key, reply)

        with patch.object(projection, "project", wraps=projection.project) as project:
            with patch.object(flow, "receive", side_effect=receive_at_boundary):
                result = host().run(plan, "same")
            self.assertEqual(result[0], "RETIRED" if revoked else "PROJECTED")
            self.assertEqual(balance(), (2, 0, 6))
            self.assertEqual(project.call_count, 0 if revoked else 1)
            old_key, old = captured[0]
            self.assertEqual(actual_receive(old_key, old), ("DUPLICATE", None))
            self.assertEqual(balance(), (2, 0, 6))
            if not revoked:
                self.assertEqual(result[1]["support"]["paths"], ((1,),))
                if cap == 1:  # Previously reserved work was not retroactively re-priced.
                    with patch.object(flow, "offer", wraps=flow.offer) as offer:
                        self.assertEqual(host().run(plan, "new"), ("PLAN_REJECTED", None))
                        offer.assert_not_called()
                self.assertEqual(balance(), (2, 0, 6))
                return

            # Pair the denied high-budget plan with a fitting plan while denied.
            with patch.object(flow, "offer", wraps=flow.offer) as offer:
                self.assertEqual(host().run(plan, "same"), ("PLAN_REJECTED", None))
                if not allowed:
                    self.assertEqual(host().run(plan | {"rule_visits": 1}, "same"), ("PLAN_REJECTED", None))
                offer.assert_not_called()
            self.assertEqual(balance(), (2, 0, 6))
            allowed, cap = True, 4
            generation += 1

            def reject_old_then_receive(key, reply):
                self.assertIsNot(key, old_key)
                self.assertEqual(balance(), (2, 4, 2))
                self.assertEqual(actual_receive(key, old), ("MISBOUND", None))
                self.assertEqual(actual_receive(old_key, old), ("DUPLICATE", None))
                self.assertEqual(balance(), (2, 4, 2))
                return actual_receive(key, reply)

            with patch.object(flow, "receive", side_effect=reject_old_then_receive):
                status, evidence = host().run(plan, "same")
            self.assertEqual(status, "PROJECTED")
            self.assertEqual(evidence["support"]["paths"], ((1,),))
            self.assertEqual(balance(), (4, 0, 4))
            project.assert_called_once()

    def test_old_initial_delivery_overlaps_new_reservation(self):
        for order in ("old-first", "new-first", "second-revocation"):
            with self.subTest(order=order), TemporaryDirectory() as d:
                ledger = Ledger(Path(d) / "overlap.sqlite")
                try:
                    self.overlap(ledger, order)
                finally:
                    ledger.close()

    def overlap(self, ledger, order):
        tip = ledger.append(GENESIS, (
            Record("parent(a,b)", "synthetic", 7),
            Record("parent(a,b)", "operator", 9, "ADMIT", 1),
        ))
        flow = projection.LocalGroundProjection(ledger, tip, 8)
        plan = {"schema": "ground-projection/1", "tip": tip, "epoch": 0,
                "rule_visits": 4, "nodes": [
                    ["solve", "horn/56-v1", "fixed-query", "verified-proof", "readonly-local"],
                    ["project", "evidence/72-v1", "verified-proof", "support", "readonly-local"]],
                "edges": [["solve", "project"]]}
        balance = flow._parent.balance
        receive = flow.receive
        generation, allowed = 0, True
        def host():
            return FixedPlanHost(flow, allowed=allowed, trusted_tip=tip,
                                 trusted_epoch=0, max_visits=5)

        observed = {}

        def overlap_at_old_boundary(old_key, old):
            nonlocal generation, allowed
            self.assertEqual((old.status, dict(old.used)["rule_visits"]), ("PUBLISHED", 2))
            allowed, generation = False, generation + 1
            flow._parent.retire(old_key)
            self.assertEqual(balance(), (0, 4, 4))
            allowed, generation = True, generation + 1
            self.assertEqual((generation, allowed), (2, True))
            with patch.object(flow, "offer", wraps=flow.offer) as offer:
                self.assertEqual(host().run(plan | {"rule_visits": 5}, "same"),
                                 ("PLAN_REJECTED", None))
                offer.assert_not_called()
            self.assertEqual(balance(), (0, 4, 4))
            new_generation = generation

            def overlap_at_new_boundary(key, reply):
                nonlocal generation, allowed
                self.assertIsNot(key, old_key)
                self.assertEqual((reply.status, dict(reply.used)["rule_visits"]), ("PUBLISHED", 2))
                self.assertEqual(balance(), (0, 8, 0))
                self.assertEqual(receive(key, old), ("MISBOUND", None))
                self.assertEqual(balance(), (0, 8, 0))
                project.assert_not_called()
                self.assertEqual(receive(old_key, reply), ("MISBOUND", None))
                self.assertEqual(balance(), (0, 8, 0))
                project.assert_not_called()
                if order == "second-revocation":
                    allowed, generation = False, generation + 1
                if order == "old-first":
                    observed["old"] = receive(old_key, old)
                    self.assertEqual(observed["old"], ("RETIRED", None))
                    self.assertEqual(balance(), (2, 4, 2))
                    project.assert_not_called()
                if not allowed or new_generation != generation:
                    flow._parent.retire(key)
                result = receive(key, reply)
                self.assertEqual(result[0], "RETIRED" if order == "second-revocation" else "PROJECTED")
                self.assertEqual(project.call_count, 0 if order == "second-revocation" else 1)
                if order != "old-first":
                    self.assertEqual(balance(), (2, 4, 2))
                    observed["old"] = receive(old_key, old)
                    self.assertEqual(observed["old"], ("RETIRED", None))
                self.assertEqual(balance(), (4, 0, 4))
                calls = project.call_count
                for receipt_key, outcome in ((old_key, old), (key, reply)):
                    self.assertEqual(receive(receipt_key, outcome), ("DUPLICATE", None))
                    self.assertEqual(balance(), (4, 0, 4))
                    self.assertEqual(project.call_count, calls)
                return result

            with patch.object(flow, "receive", side_effect=overlap_at_new_boundary):
                observed["new"] = host().run(plan, "same")
            return observed["old"]

        with patch.object(projection, "project", wraps=projection.project) as project:
            # The nested observer has its own result; do not return it to the old caller.
            with patch.object(flow, "receive", side_effect=overlap_at_old_boundary):
                old_result = host().run(plan, "same")
            self.assertEqual(old_result, ("RETIRED", None))
            self.assertEqual(old_result, observed["old"])
            status, evidence = observed["new"]
            if order == "second-revocation":
                self.assertEqual((status, evidence), ("RETIRED", None))
                project.assert_not_called()
            else:
                self.assertEqual(status, "PROJECTED")
                self.assertEqual(evidence["support"]["paths"], ((1,),))
                project.assert_called_once()
