import unittest

from reproduction.claim_bound_reward_dev import Ticket, measure


class ClaimBoundRewardTests(unittest.TestCase):
    target = ("target", "current-v1")

    def test_matching_independent_receipt_yields_one(self):
        ticket = Ticket(*self.target, True, True)
        self.assertEqual(measure(self.target, "VERIFIED", (ticket,), 7), (1, 1, 1, 7))

    def test_irrelevant_receipt_increases_only_legacy_bonus(self):
        other = Ticket("irrelevant", "current-v1", True, True)
        self.assertEqual(measure(self.target, "UNKNOWN", (), 7), (0, 0, 1, 7))
        self.assertEqual(measure(self.target, "UNKNOWN", (other,), 7), (1, 0, 1, 7))

    def test_verified_without_current_independent_receipt_is_rejected(self):
        for tickets in ((), (Ticket("target", "old", True, True),),
                        (Ticket(*self.target, False, True),),
                        (Ticket("irrelevant", "current-v1", True, True),),
                        (Ticket(*self.target, True, False),)):
            with self.subTest(tickets=tickets), self.assertRaises(ValueError):
                measure(self.target, "VERIFIED", tickets, 7)
