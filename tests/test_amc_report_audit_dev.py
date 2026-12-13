from dataclasses import replace
from datetime import date
import unittest

from logistream.core.gkr import Context, Fact, Query, Retraction, Store, UNKNOWN, VALUE
from logistream.core.gkr_replay import pin
from reproduction.amc_report_audit_dev import audit


A, B, C, D = (date(2026, 1, i) for i in range(1, 5))
Q = Query("hall", "seat_count", A, A, Context("UTC"))
ROOT = Fact("r", "hall", A, "UTC", "r", "Reported", "seat_count", 10, A, B,
            "DynamicObservation")
COPY = replace(ROOT, rid="copy")


class ReportAudit(unittest.TestCase):
    def test_fixed_calendar_and_origins(self):
        store = Store()
        rows = (ROOT, COPY, replace(ROOT, rid="x", evidence="x", entity="other", value=8),
                replace(ROOT, rid="new", evidence="new", known_at=B,
                        valid_from=B, valid_to=None, value=11),
                replace(ROOT, rid="late", evidence="late", known_at=C, value=12),
                Retraction("w", "hall", D, "UTC", "notice", "Observed", "r"))
        for row in rows:
            store.append(row)
        snapshot = pin(store)
        # Independently enumerated, not derived from Store.asof or evaluate.
        original = (("r", "r", 10), ("copy", "r", 10))
        late = (("late", "late", 12),)
        for valid, known, reports, conflict, suspect, status, value in (
            (A, A, original, False, (), VALUE, 10),
            (A, B, original, False, (), VALUE, 10),
            (B, C, (("new", "new", 11),), False, (), VALUE, 11),
            (A, C, original + late, True, (), UNKNOWN, None),
            (A, D, original[1:] + late, True, ("copy",), UNKNOWN, None),
        ):
            query = replace(Q, t_valid=valid, t_known=known)
            result = audit(store, snapshot, query)
            again = audit(store, snapshot, query)
            self.assertEqual(result.bound.result, again.bound.result)
            self.assertEqual(result.bound.inputs, again.bound.inputs)
            self.assertEqual(result, replace(again, bound=result.bound))
            self.assertEqual((result.reports, result.conflict, result.unresolved),
                             (reports, conflict, suspect))
            self.assertEqual(result.origins, {root for rid, root, _ in reports if rid not in suspect})
            self.assertEqual(result.withdrawals, (("r", "w", "notice"),) if known == D else ())
            answer = result.bound.result
            self.assertEqual((answer.status, answer.value), (status, value))
            self.assertEqual(answer.trust, "Reported" if status == VALUE else "Unknown")
        self.assertEqual(tuple(store.log), rows)
        self.assertEqual(pin(store).contents, snapshot.contents)

    def test_no_inferred_roots(self):
        store = Store()
        for row in (ROOT, replace(COPY, rid="missing", evidence="absent"),
                    replace(COPY, rid="u", evidence="v"), replace(COPY, rid="v", evidence="u"),
                    replace(COPY, rid="changed", value=20)):
            store.append(row)
        result = audit(store, pin(store), Q)
        self.assertEqual(result.unresolved, ("missing", "u", "v", "changed"))
        self.assertTrue(result.conflict)
        self.assertEqual(result.origins, {"r"})

    def test_withdrawn_root_does_not_silently_validate_a_copy(self):
        store = Store()
        store.append(ROOT)
        old = pin(store)
        store.append(COPY)
        self.assertIsNone(audit(store, old, Q))
        store.append(Retraction("w", "hall", B, "UTC", "notice", "Observed", "r"))
        result = audit(store, pin(store), replace(Q, t_known=B))
        self.assertEqual(result.bound.result.status, VALUE)  # GKR withdraws one ID only
        self.assertEqual(result.reports, (("copy", "r", 10),))
        self.assertFalse(result.conflict)
        self.assertEqual(result.origins, frozenset())
        self.assertEqual(result.unresolved, ("copy",))

    def test_stale_or_unsupported_is_not_clean(self):
        for row in (replace(COPY, value=True), replace(COPY, tz="Asia/Tokyo"),
                    replace(COPY, status="Hypothesis"), replace(COPY, attribute="weight")):
            store = Store()
            store.append(ROOT)
            old = pin(store)
            store.append(row)
            self.assertIsNone(audit(store, old, Q))
            self.assertIsNone(audit(store, pin(store), Q))
