"""#87: handwritten bitemporal stock oracle. No clock, database or external inputs."""
from dataclasses import replace
from datetime import date
import unittest

from logistream.core.gkr import (
    CONDITIONAL, UNKNOWN, Context, Event, Fact, Query, Retraction, Rule, Store, evaluate,
)


def day(i):
    return date(2024, 1, i)


def movement(rid, known, valid, kind, quantity):
    return Event(rid, "sku", day(known), "UTC", "dev:" + rid, "Reported",
                 kind, day(valid), (("qty", quantity),))


def batches(ship_first):
    yield (Rule("rule", "*", day(1), "UTC", "spec", "Verified", "stock", "stock_level", 1, day(1)),
           Fact("base", "sku", day(1), "UTC", "count", "Observed", "initial_stock", 0, day(1)))
    yield (movement("plan", 2, 4, "receive", 1),)
    pair = (movement("z", 3, 3, "receive", 3), movement("a", 3, 3, "ship", 2))
    yield pair[::-1] if ship_first else pair
    yield (movement("late", 4, 2, "receive", 2),)
    yield (Retraction("undo", "sku", day(5), "UTC", "review", "Observed", "z"),)


class EventGrid(unittest.TestCase):
    def test_two_orders_five_knowledge_cuts_four_valid_dates(self):
        for ship_first in (False, True):
            # Columns: valid days 1..4. Rows: knowledge cuts after each batch.
            # A negative intermediate stock is inconsistent, not a zero balance.
            expected = (
                (0, 0, 0, 0),
                (0, 0, 0, 1),
                (0, 0, None, None) if ship_first else (0, 0, 1, 2),
                (0, 2, 3, 4),  # late +2 precedes both day-3 events
                (0, 2, 0, 1),  # +3 withdrawn; the late +2 still covers the shipment
            )
            store = Store()
            prefix = {}
            for known, batch in enumerate(batches(ship_first), 1):
                for event in batch:
                    store.append(event)
                before = tuple(store.log)
                for valid, value in enumerate(expected[known-1], 1):
                    q = Query("sku", "stock", day(valid), day(known), Context("UTC"))
                    result = evaluate(store, q)
                    prefix[q] = result
                    with self.subTest(ship_first=ship_first, known=known, valid=valid):
                        self.assertEqual(result.status, UNKNOWN if value is None else CONDITIONAL)
                        self.assertEqual(result.value, value)
                        if value is None:
                            self.assertEqual(result.reason, "stock below zero at a")
                        else:
                            self.assertTrue(result.assumptions)  # no completeness declaration
                        tied = ("a", "z") if ship_first else ("z", "a")
                        deps = ("rule", "base")
                        if known == 5 and valid >= 3:
                            deps += ("undo",)
                        if known >= 4 and valid >= 2:
                            deps += ("late",)
                        if known >= 3 and valid >= 3:
                            deps += ("a",) if known == 5 else tied
                        if known >= 2 and valid == 4:
                            deps += ("plan",)
                        self.assertEqual(result.deps, deps)
                self.assertEqual(tuple(store.log), before)
            # The knowledge cut on the complete log must reproduce the prefix,
            # including withdrawals, trust, reasons, rule, assumptions and evidence IDs.
            for q, old in prefix.items():
                self.assertEqual(evaluate(store, q), old)
            self.assertEqual(tuple(store.log), before)

    def test_duplicate_ids_do_not_mutate_history_even_after_withdrawal(self):
        store = Store()
        for batch in batches(False):
            for event in batch:
                store.append(event)
            if batch[0].known_at == day(3):
                original = batch[0]
                self.check_duplicate(store, original)
        self.check_duplicate(store, replace(original, known_at=day(5), payload=(("qty", 7),)))
        store.append(replace(original, rid="correction", known_at=day(5), payload=(("qty", 7),)))
        q = Query("sku", "stock", day(3), day(5), Context("UTC"))
        self.assertEqual(evaluate(store, q).value, 7)

    def check_duplicate(self, store, candidate):
        before = tuple(store.log)
        with self.assertRaisesRegex(ValueError, "duplicate record id"):
            store.append(candidate)
        self.assertEqual(tuple(store.log), before)
