"""#96 bounded comparison: same-valued report roots across one withdrawal."""
from dataclasses import replace
from datetime import date
import unittest

from logistream.core.gkr import Context, Fact, Query, Retraction, Store, VALUE
from logistream.core.gkr_replay import pin, replay
from reproduction.amc_report_audit_dev import audit


DAY = date(2026, 1, 1)
QUERY = Query("hall", "seat_count", DAY, DAY, Context("UTC"))
ORIGINAL = Fact("a", "hall", DAY, "UTC", "a", "Reported", "seat_count",
                7, DAY, None, "DynamicObservation")
OTHER = replace(ORIGINAL, rid="b", evidence="b")
COPY = replace(ORIGINAL, rid="c")


def rebuild(rows):
    store = Store()
    for row in rows:
        store.append(row)
    return store


def recompute(rows):
    """Full scan for the fixed fixture only: one subject, value, day and window."""
    facts = {row.rid: row.evidence for row in rows if type(row) is Fact}
    withdrawn = {row.target for row in rows if type(row) is Retraction}
    live = {rid: source for rid, source in facts.items() if rid not in withdrawn}
    roots = {source for source in live.values() if live.get(source) == source}
    return live, roots


class PairedWithdrawal(unittest.TestCase):
    def compare(self, store, checkpoint, rows, deps):
        before = tuple(store.log)
        actual = audit(store, checkpoint, QUERY)
        self.assertIsNotNone(actual)
        self.assertEqual(actual.reports,
                         tuple((rid, root, 7) for rid, root in rows[0].items()))
        self.assertEqual(({rid: root for rid, root, _ in actual.reports},
                          actual.origins), recompute(before))
        self.assertEqual(actual.origins, rows[1])
        self.assertFalse(actual.conflict)
        self.assertEqual(actual.unresolved, ())
        result = actual.bound.result
        self.assertEqual((result.status, result.value, result.trust),
                         (VALUE, 7, "Reported"))
        self.assertCountEqual(result.deps, deps)
        self.assertEqual(replay(store, checkpoint, QUERY, 128, actual.bound), result)
        self.assertEqual(tuple(store.log), before)
        return actual

    def test_same_value_and_row_count_do_not_hide_loss_of_an_original(self):
        original = ({"a": "a", "b": "b"}, {"a", "b"})
        with_copy = ({"a": "a", "b": "b", "c": "a"}, {"a", "b"})
        # The arms have identical prefixes and last records except for target.
        cases = (
            ("b", ({"a": "a", "c": "a"}, {"a"}), ("a", "notice", "c")),
            ("c", original, ("a", "b", "notice")),
        )
        for target, expected, deps in cases:
            with self.subTest(target=target):
                store = rebuild((ORIGINAL, OTHER))
                initial_pin = pin(store)
                initial = self.compare(store, initial_pin, original, ("a", "b"))
                self.assertEqual(initial.withdrawals, ())

                store.append(COPY)
                prior_pin = pin(store)
                prior = self.compare(store, prior_pin, with_copy, ("a", "b", "c"))
                self.assertEqual(prior.withdrawals, ())

                notice = Retraction("notice", "hall", DAY, "UTC", "notice",
                                    "Observed", target)
                store.append(notice)
                current_pin = pin(store)
                current = self.compare(store, current_pin, expected, deps)
                self.assertEqual(len(current.reports), 2)
                self.assertEqual(current.withdrawals, ((target, "notice", "notice"),))

                for old_pin, old in ((initial_pin, initial), (prior_pin, prior)):
                    self.assertIsNone(audit(store, old_pin, QUERY))
                    self.assertIsNone(replay(store, old_pin, QUERY, 128, old.bound))
                    self.assertIsNone(replay(store, current_pin, QUERY, 128, old.bound))
                    rebound = replace(old.bound, snapshot=current_pin)
                    self.assertIsNone(replay(store, current_pin, QUERY, 128, rebound))

                # The old pin cannot move to this Store; replay with its own pin.
                historical = rebuild((ORIGINAL, OTHER, COPY))
                rebuilt_pin = pin(historical)
                self.assertEqual(rebuilt_pin.contents, prior_pin.contents)
                self.assertIsNone(audit(historical, prior_pin, QUERY))
                self.assertIsNone(replay(historical, rebuilt_pin, QUERY, 128, prior.bound))
                rebuilt = self.compare(historical, rebuilt_pin, with_copy, ("a", "b", "c"))
                self.assertEqual(rebuilt.bound.result, prior.bound.result)
                self.assertEqual(rebuilt.bound.inputs, prior.bound.inputs)
                self.assertEqual(tuple(store.log), (ORIGINAL, OTHER, COPY, notice))


if __name__ == "__main__":
    unittest.main()
