"""Public synthetic controls for the optional #109 development route."""
from dataclasses import replace
import unittest

from logistream.core.ledger import GENESIS, Ledger, Record, solve
from reproduction.hme_catchup_dev import Catchup, Reading, address


class HMECatchupTest(unittest.TestCase):
    def setUp(self):
        self.ledger = Ledger(":memory:")
        self.addCleanup(self.ledger.close)
        self.owner = Catchup(self.ledger)
        a, u = "parent(a,b)", "parent(g,h)"
        self.rows = (
            Record(a, "first source", 1),
            Record(a, "second source", 2),
            Record(u, "unrelated source", 3),
            Record(a, "operator", 4, "ADMIT", 1),
            Record(u, "operator", 5, "ADMIT", 3),
            Record(a, "operator", 6, "RETRACT", 1),
            Record(a, "operator", 7, "ADMIT", 2),
        )
        self.tip = self.ledger.append(GENESIS, self.rows[:4])
        self.n = 4
        for n in range(1, 5):
            self.assertEqual(self.deliver(n), "applied")

    def append(self, through):
        self.tip = self.ledger.append(self.tip, self.rows[self.n:through])
        self.n = through

    def deliver(self, n, row=None):
        return self.owner.deliver(self.tip, n, self.rows[n - 1] if row is None else row)

    def check(self, status, used=False, supports=()):
        snap, _, pin = self.ledger.read(self.tip)
        self.assertEqual(solve(snap, pin, "ancestor(a,b)").status, status)
        self.assertEqual(self.owner.read(self.tip, address(pin, self.n), allowed=True, budget=2),
                         Reading(status, used, supports))

    def test_false_current_claim_and_genuine_catchup(self):
        self.check("VERIFIED", True, (1,))
        self.append(5)
        self.assertEqual(self.deliver(5), "applied")
        self.check("VERIFIED", True, (1,))

        self.append(6)
        self.check("NONDERIVED")
        self.append(7)
        # Exact answer agrees with the original value, but support 1 is stale.
        self.assertEqual(self.deliver(7), "gap")
        self.check("VERIFIED", False, (2,))
        self.assertEqual(self.deliver(6), "applied")
        self.check("VERIFIED", False, (2,))
        self.assertEqual(self.deliver(7), "applied")
        self.check("VERIFIED", True, (2,))

        self.assertEqual(self.deliver(6), "duplicate")
        self.assertEqual(self.deliver(7), "duplicate")
        self.assertEqual(self.deliver(7, replace(self.rows[6], ref=1)), "rejected")
        self.assertEqual(self.deliver(7, replace(self.rows[6], source="copy")), "rejected")
        self.check("VERIFIED", True, (2,))

    def test_missing_before_unrelated_delivery_and_policy_limits(self):
        original_tip = self.tip
        self.append(5)
        self.check("VERIFIED", True, (1,))
        self.assertEqual(self.deliver(5, replace(self.rows[4], source="copy")), "rejected")
        self.check("VERIFIED", True, (1,))
        self.assertEqual(self.deliver(5), "applied")
        self.check("VERIFIED", True, (1,))

        q = address(self.tip, self.n)
        self.assertEqual(self.owner.read(self.tip, q, allowed=True, budget=1),
                         Reading("VERIFIED", False, (1,)))
        for allowed, budget in ((False, 2), (1, 2), (True, 0), (True, True)):
            with self.subTest(allowed=allowed, budget=budget):
                self.assertEqual(self.owner.read(self.tip, q, allowed=allowed, budget=budget),
                                 Reading("UNKNOWN"))
        for supplied in (address(original_tip, 4), address(self.tip, 4),
                         replace(q, version=replace(q.version, router="other"))):
            self.assertEqual(self.owner.read(self.tip, supplied, allowed=True, budget=2),
                             Reading("UNKNOWN"))
        self.assertEqual(self.owner.read(original_tip, q, allowed=True, budget=2),
                         Reading("UNKNOWN"))

    def test_other_edges_are_not_assumed_irrelevant(self):
        self.tip = self.ledger.append(self.tip, (Record("parent(a,g)", "unclassified", 5),))
        self.n = 5
        self.assertEqual(self.owner.deliver(self.tip, 5, Record("parent(a,g)", "unclassified", 5)),
                         "rejected")
        self.check("VERIFIED", False, (1,))

    def test_unrelated_read_does_not_skip_later_required_round_trip(self):
        self.append(5)
        self.check("VERIFIED", True, (1,))
        # Use the same origin for the re-admission. Matching final support
        # as well as matching truth still cannot stand in for application.
        reopened = Record("parent(a,b)", "operator", 7, "ADMIT", 1)
        self.tip = self.ledger.append(self.tip, (self.rows[5], reopened))
        self.n = 7
        self.check("VERIFIED", False, (1,))
        self.assertEqual(self.deliver(6), "gap")
        self.assertEqual(self.deliver(7, reopened), "gap")
        self.assertEqual(self.deliver(5), "applied")
        self.check("VERIFIED", False, (1,))
        self.assertEqual(self.deliver(6), "applied")
        self.check("VERIFIED", False, (1,))
        self.assertEqual(self.deliver(7, reopened), "applied")
        self.check("VERIFIED", True, (1,))
