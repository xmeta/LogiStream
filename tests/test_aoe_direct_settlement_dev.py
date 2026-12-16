"""Fixed synthetic controls for the #355 direct local settlement probe."""
from contextlib import contextmanager
from dataclasses import replace
from sqlite3 import ProgrammingError
import unittest
from unittest.mock import patch

from logistream.core.ledger import GENESIS, Ledger, Record
from logistream.core.reasoning_transaction import Budget, BudgetExhausted, Coordinator, Published
from reproduction.aoe_direct_settlement_dev import DirectParent

TEXT = "ancestor(a,b)"
REQUEST = "routing-control"


@contextmanager
def coordinator():
    ledger = Ledger(":memory:")
    try:
        co = Coordinator(ledger, GENESIS)
        facts = [Record(f"parent(a,{n})", "synthetic", i)
                 for i, n in enumerate(("b", "c"), 1)]
        co.admit(facts + [replace(r, status="ADMIT", ref=i)
                          for i, r in enumerate(facts, 1)])
        yield co, ledger
    finally:
        ledger.close()


class DirectSettlementDevelopmentTests(unittest.TestCase):
    def check_balance(self, parent, expected, ceiling):
        observed = parent.balance()
        self.assertEqual(observed, expected)
        self.assertGreaterEqual(min(observed), 0)
        self.assertEqual(sum(observed), ceiling)

    def check_receipt(self, parent, key, outcome, status, *, passes=False):
        received, payload = parent.receive(key, outcome)
        self.assertEqual(received, status)
        if passes:
            self.assertIs(type(payload), Published)
            self.assertIs(payload, outcome.published)
        else:
            self.assertIsNone(payload)

    def test_cancelled_attempt_keeps_work_and_id_can_be_used_for_another_attempt(self):
        with coordinator() as (co, _):
            parent = DirectParent(co, 5)
            old = parent.offer(TEXT, REQUEST, 3)
            cancelled = parent.call(old, cancel_after_run=True)
            self.assertEqual(cancelled.status, "CANCELLED")
            self.assertIsNone(cancelled.published)
            self.assertEqual(dict(cancelled.used)["rule_visits"], 2)
            self.check_balance(parent, (0, 3, 2), 5)
            self.check_receipt(parent, old, cancelled, "CANCELLED")
            self.check_balance(parent, (2, 0, 3), 5)

            live = parent.offer(TEXT, REQUEST, 3)
            current = parent.call(live)
            self.assertIsNot(live, old)
            self.assertEqual(cancelled.request_id, current.request_id)
            self.assertEqual(dict(current.used)["rule_visits"], 2)
            with self.assertRaisesRegex(ValueError, "one direct execution"):
                parent.call(live)
            self.check_receipt(parent, live, cancelled, "MISBOUND")
            self.check_receipt(parent, old, cancelled, "DUPLICATE")
            self.check_balance(parent, (2, 3, 0), 5)
            self.check_receipt(parent, live, current, "FORWARDED", passes=True)
            self.check_receipt(parent, live, current, "DUPLICATE")
            self.check_balance(parent, (4, 0, 1), 5)

    def test_native_publications_are_gated_in_both_delivery_orders(self):
        for old_first in (True, False):
            with self.subTest(old_first=old_first), coordinator() as (co, _):
                parent = DirectParent(co, 6)
                old = parent.offer(TEXT, REQUEST, 3)
                late = parent.call(old)
                parent.retire(old)
                with self.assertRaisesRegex(ValueError, "invalid live call"):
                    parent.call(old)
                self.check_balance(parent, (0, 3, 3), 6)
                live = parent.offer(TEXT, REQUEST, 3)
                current = parent.call(live)
                self.assertIsNot(late, current)
                self.assertEqual(late, current)
                self.assertEqual(late.status, "PUBLISHED")
                self.assertIsNot(late.published, current.published)
                self.check_balance(parent, (0, 6, 0), 6)

                copy = replace(current)
                self.assertEqual(copy, current)
                self.assertIsNot(copy, current)
                oversized = replace(current, used=tuple(sorted(
                    (dict(current.used) | {"rule_visits": 4}).items())))
                for wrong_key, wrong_result in ((live, late), (old, current),
                                                 (object(), current), (live, copy),
                                                 (live, oversized)):
                    self.check_receipt(parent, wrong_key, wrong_result, "MISBOUND")
                self.check_balance(parent, (0, 6, 0), 6)

                deliveries = [(old, late, "RETIRED", False),
                              (live, current, "FORWARDED", True)]
                if not old_first:
                    deliveries.reverse()
                for i, (key, reply, expected, passes) in enumerate(deliveries):
                    self.check_receipt(parent, key, reply, expected, passes=passes)
                    self.check_balance(parent, ((2, 3, 1), (4, 0, 2))[i], 6)
                    self.check_receipt(parent, key, reply, "DUPLICATE")
                    self.check_balance(parent, ((2, 3, 1), (4, 0, 2))[i], 6)

    def test_epoch_only_invalidation_and_native_stale_do_not_forward(self):
        for epoch_only_after_call in (True, False):
            with self.subTest(epoch_only_after_call=epoch_only_after_call), coordinator() as (co, _):
                parent = DirectParent(co, 4)
                key = parent.offer(TEXT, REQUEST, 3)
                if epoch_only_after_call:
                    outcome = parent.call(key)
                    snap, tip, epoch = co.current()
                    co.restored(tip)
                    self.assertEqual(co.current(), (snap, tip, epoch + 1))
                    self.assertEqual((outcome.status, outcome.tip, outcome.epoch),
                                     ("PUBLISHED", tip, epoch))
                else:
                    record = Record("parent(b,c)", "synthetic", 3)
                    co.admit((record, replace(record, status="ADMIT", ref=5)))
                    outcome = parent.call(key)
                    self.assertEqual(outcome.status, "STALE")
                self.check_receipt(parent, key, outcome, "STALE")
                self.check_receipt(parent, key, outcome, "DUPLICATE")
                self.check_balance(parent, (2, 0, 2), 4)

    def test_native_boundary_including_exhaustion_then_cancel(self):
        for fuel, cancel, expected_status, expected_receipt in (
            (1, False, "UNKNOWN", "UNKNOWN"),
            (1, True, "UNKNOWN", "UNKNOWN"),
            (2, False, "PUBLISHED", "FORWARDED"),
            (2, True, "CANCELLED", "CANCELLED"),
        ):
            with self.subTest(fuel=fuel, cancel=cancel), coordinator() as (co, _):
                native = co.begin(TEXT, REQUEST, Budget(rule_visits=fuel))
                try:
                    native.run(rank=None, loops=0)
                except BudgetExhausted:
                    self.assertEqual(native.state, "EXHAUSTED")
                if cancel:
                    native.cancel()
                    self.assertEqual(native.state, "EXHAUSTED" if fuel == 1 else "CANCELLED")
                expected = native.publish(policy="discard")

                parent = DirectParent(co, 3)
                key = parent.offer(TEXT, REQUEST, fuel)
                actual = parent.call(key, cancel_after_run=cancel)
                self.assertEqual(actual, expected)
                self.assertEqual((actual.status, dict(actual.used)["rule_visits"]),
                                 (expected_status, fuel))
                self.check_balance(parent, (0, fuel, 3 - fuel), 3)
                self.check_receipt(parent, key, actual, expected_receipt,
                                   passes=expected_status == "PUBLISHED")
                self.check_receipt(parent, key, actual, "DUPLICATE")
                self.check_balance(parent, (fuel, 0, 3 - fuel), 3)

    def test_unreceived_or_missing_native_terminal_never_refunds(self):
        with coordinator() as (co, ledger):
            parent = DirectParent(co, 5)
            old = parent.offer(TEXT, REQUEST, 3)
            outcome = parent.call(old)
            parent.retire(old)
            self.check_balance(parent, (0, 3, 2), 5)
            with self.assertRaisesRegex(ValueError, "allowance"):
                parent.offer(TEXT, REQUEST, 3)
            self.check_receipt(parent, old, outcome, "RETIRED")
            self.check_receipt(parent, old, outcome, "DUPLICATE")
            self.check_balance(parent, (2, 0, 3), 5)

            # Fuel must reach the positive candidate, so the native call
            # reaches its publication-time read rather than early UNKNOWN.
            failed = parent.offer(TEXT, REQUEST, 3)
            ledger.close()
            with self.assertRaises(ProgrammingError):
                parent.call(failed)
            with self.assertRaisesRegex(ValueError, "one direct execution"):
                parent.call(failed)
            parent.retire(failed)
            self.check_receipt(parent, failed, outcome, "MISBOUND")
            with self.assertRaisesRegex(ValueError, "allowance"):
                parent.offer(TEXT, REQUEST, 1)
            self.check_balance(parent, (2, 3, 0), 5)

    def test_retained_row_count_on_a_long_bounded_sequence(self):
        with coordinator() as (co, _):
            ceiling = 64
            parent = DirectParent(co, ceiling)
            first = None
            for spent in range(1, ceiling + 1):
                key = parent.offer(TEXT, REQUEST, 1)
                outcome = parent.call(key)
                if first is None:
                    first = key, outcome
                self.check_receipt(parent, key, outcome, "UNKNOWN")
                self.check_receipt(parent, *first, "DUPLICATE")
                self.check_balance(parent, (spent, 0, ceiling - spent), ceiling)
                # This dev table intentionally retains settled rows; it cannot
                # grow without consuming at least one tick of this fixed cap.
                self.assertEqual(len(parent._pending), spent)
            with self.assertRaisesRegex(ValueError, "allowance"):
                parent.offer(TEXT, REQUEST, 1)


    def test_logical_request_reissue_requires_settlement_and_no_prior_forward(self):
        with coordinator() as (co, _):
            parent = DirectParent(co, 20)
            old = parent.offer(TEXT, REQUEST, 3)
            late = parent.call(old)
            parent.retire(old)
            self.check_balance(parent, (0, 3, 17), 20)
            live = parent.offer(TEXT, REQUEST, 3)
            current = parent.call(live)
            self.check_balance(parent, (0, 6, 14), 20)
            self.check_receipt(parent, old, late, "RETIRED")
            self.assertEqual(late, current)
            self.check_receipt(parent, live, late, "MISBOUND")
            self.check_receipt(parent, live, current, "FORWARDED", passes=True)
            self.check_receipt(parent, old, late, "DUPLICATE")
            with self.assertRaisesRegex(ValueError, "already forwarded"):
                parent.offer(TEXT, REQUEST, 3)
            with self.assertRaisesRegex(ValueError, "different query"):
                parent.offer("ancestor(a,c)", REQUEST, 3)
            self.check_balance(parent, (4, 0, 16), 20)
            other = parent.offer(TEXT, "different-request", 3)
            self.check_receipt(parent, other, parent.call(other), "FORWARDED", passes=True)
            self.check_balance(parent, (6, 0, 14), 20)

    def test_missing_terminal_blocks_same_request_even_with_free_allowance(self):
        with coordinator() as (co, _):
            parent = DirectParent(co, 10)
            key = parent.offer(TEXT, REQUEST, 3)
            # Interrupt only the native publication's trusted read; the
            # ledger remains healthy for the subsequent offer control.
            with patch.object(co, "current", side_effect=ProgrammingError("interrupted read")):
                with self.assertRaises(ProgrammingError):
                    parent.call(key)
            parent.retire(key)
            with self.assertRaisesRegex(ValueError, "unsettled"):
                parent.offer(TEXT, REQUEST, 3)
            self.check_balance(parent, (0, 3, 7), 10)
            other = parent.offer(TEXT, "different-request", 3)
            self.check_receipt(parent, other, parent.call(other), "FORWARDED", passes=True)
            self.check_balance(parent, (2, 3, 5), 10)


    def test_retired_unstarted_request_can_use_a_separate_allowance(self):
        with coordinator() as (co, _):
            parent = DirectParent(co, 7)
            old = parent.offer(TEXT, REQUEST, 3)
            parent.retire(old)
            self.check_balance(parent, (0, 3, 4), 7)
            live = parent.offer(TEXT, REQUEST, 3)
            current = parent.call(live)
            with self.assertRaisesRegex(ValueError, "invalid live call"):
                parent.call(old)
            self.check_receipt(parent, old, current, "MISBOUND")
            self.check_balance(parent, (0, 6, 1), 7)
            self.check_receipt(parent, live, current, "FORWARDED", passes=True)
            self.check_balance(parent, (2, 3, 2), 7)


if __name__ == "__main__":
    unittest.main()
