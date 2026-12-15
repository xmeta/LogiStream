"""#122 public control: a checked search result is not a published answer."""

from dataclasses import replace
import unittest
from unittest.mock import patch

from logistream.core.ledger import Answer, GENESIS, Ledger, Record
from logistream.core.reasoning_transaction import Budget, Coordinator


class RoutingPublicationDevelopmentTests(unittest.TestCase):
    def test_fixed_route_preference_reverses_at_the_publication_check_budget(self):
        ledger = Ledger(":memory:")
        self.addCleanup(ledger.close)
        coordinator = Coordinator(ledger, GENESIS)
        reports = [Record(f"parent(a,{name})", "synthetic", i)
                   for i, name in enumerate(("b", "c"), 1)]
        coordinator.admit(reports + [replace(r, status="ADMIT", ref=i)
                                     for i, r in enumerate(reports, 1)])
        snapshot, tip, epoch = coordinator.current()

        def prefer_c(rule):
            # A fixed ordering hint, not a learned policy or a check of the query.
            return rule[0][2] != "c"

        for cap in (2, 3):
            for endpoint, rank, search_checks in (
                ("b", None, 1), ("b", prefer_c, 2),
                ("c", None, 2), ("c", prefer_c, 1),
            ):
                with self.subTest(cap=cap, endpoint=endpoint, hinted=rank is not None):
                    text = f"ancestor(a,{endpoint})"
                    tx = coordinator.begin(text, "routing-control", Budget(proof_checks=cap))
                    self.assertEqual(tx.run(rank=rank), "VERIFIED")
                    candidate = tx.workspace()["answer"]
                    # Test-side audit outside the transaction meter. Neither
                    # route fails because of invalid evidence or a stale tip.
                    self.assertTrue(candidate.recheck(snapshot, tip, text))
                    self.assertEqual(tx.meter.used["proof_checks"], search_checks)

                    # Publish has a separate check and only the residual budget.
                    with patch.object(Answer, "recheck", autospec=True,
                                      side_effect=Answer.recheck) as recheck:
                        outcome = tx.publish()
                    self.assertEqual((outcome.tip, outcome.epoch), (tip, epoch))
                    self.assertEqual(dict(outcome.used)["proof_checks"],
                                     min(cap, search_checks + 1))
                    if search_checks == cap:
                        self.assertEqual((outcome.status, outcome.reason, outcome.published),
                                         ("UNKNOWN", "budget proof_checks", None))
                        recheck.assert_not_called()
                    else:
                        self.assertEqual(outcome.status, "PUBLISHED")
                        self.assertEqual(outcome.published.answer, candidate)
                        recheck.assert_called_once_with(candidate, snapshot, tip, text)
