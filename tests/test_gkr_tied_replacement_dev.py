"""#87: replacement of a tied event can change the fold even at equal quantity.

The caller supplies exact in-memory prefixes. This is not durable restart,
a persistent ordering policy, or a UTC-instant timezone test.
"""
from datetime import date
import unittest

from logistream.core.gkr import (
    CONDITIONAL, UNKNOWN, Context, Event, Fact, Query, Retraction, Rule, Store,
)
from logistream.core.gkr_replay import bind, pin, replay


def day(i):
    return date(2025, 1, i)


def movement(rid, known, valid, kind, quantity):
    return Event(rid, "sku", day(known), "UTC", "source:" + rid, "Observed",
                 kind, day(valid), (("qty", quantity),))


_OPENING = (
    Rule("r", "*", day(1), "UTC", "spec", "Verified", "stock", "stock_level", 1, day(1)),
    Fact("base", "sku", day(1), "UTC", "opening", "Observed", "initial_stock", 0, day(1)),
    movement("z-original", 3, 3, "receive", 3),
    movement("b-ship", 3, 3, "ship", 2),
)
_CORRECTION = (
    Retraction("undo", "sku", day(4), "UTC", "audit", "Observed", "z-original"),
    movement("a-replacement", 4, 3, "receive", 3),
)
_LATE = (movement("late", 4, 2, "receive", 2),)


def rebuilt(rows):
    store = Store()
    for row in rows:
        store.append(row)
    return store


class SameDayReplacementOrder(unittest.TestCase):
    def test_fixed_day_is_not_fixed_tied_event_order_after_correction_and_late_support(self):
        query = Query("sku", "stock", day(3), day(4), Context("UTC"))
        old_query = Query("sku", "stock", day(3), day(3), Context("UTC"))
        prior_valid = Query("sku", "stock", day(2), day(4), Context("UTC"))
        store = rebuilt(_OPENING)
        budget = 100

        # Handwritten outcomes, not derived from GKR or sorting its event list.
        history = (
            (_OPENING, CONDITIONAL, 1, "", ("r", "base", "z-original", "b-ship")),
            (_OPENING + _CORRECTION, UNKNOWN, None, "stock below zero at b-ship",
             ("r", "base", "undo", "b-ship", "a-replacement")),
            (_OPENING + _CORRECTION + _LATE, CONDITIONAL, 3, "",
             ("r", "base", "undo", "late", "b-ship", "a-replacement")),
        )
        prior_pin = candidate = None
        for i, (rows, status, value, reason, deps) in enumerate(history):
            with self.subTest(prefix=i):
                if i > 0:
                    new_rows = _CORRECTION if i == 1 else _LATE
                    for row in new_rows:
                        store.append(row)
                    self.assertIsNone(replay(store, prior_pin, query, budget, candidate))

                prior_pin = pin(store)
                candidate = bind(store, prior_pin, query, budget)
                fresh = replay(store, prior_pin, query, budget, candidate)
                self.assertEqual((fresh.status, fresh.value, fresh.reason, fresh.deps),
                                 (status, value, reason, deps))
                self.assertEqual(
                    tuple((row_id, source) for row_id, source, _ in candidate.inputs),
                    tuple((row.rid, row.evidence) for row_id in deps
                          for row in rows if row.rid == row_id),
                )
                self.assertEqual(tuple(store.log), rows)

                restored = rebuilt(rows)
                restored_pin = pin(restored)
                self.assertIsNone(replay(restored, restored_pin, query, budget, candidate))
                self.assertEqual(bind(restored, restored_pin, query, budget).result, fresh)

        old = bind(store, prior_pin, old_query, budget).result
        self.assertEqual((old.status, old.value, old.deps),
                         (CONDITIONAL, 1, ("r", "base", "z-original", "b-ship")))
        past_valid = bind(store, prior_pin, prior_valid, budget).result
        self.assertEqual((past_valid.status, past_valid.value, past_valid.deps),
                         (CONDITIONAL, 2, ("r", "base", "late")))
