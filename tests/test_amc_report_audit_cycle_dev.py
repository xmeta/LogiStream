from dataclasses import replace
from datetime import date
import unittest
from unittest.mock import patch

from logistream.core.gkr import Context, Fact, Query, Store, UNKNOWN
from logistream.core.gkr_replay import pin
from reproduction import amc_report_audit_cycle_dev as cycle
from reproduction.amc_report_audit_dev import audit


A, B, C = (date(2026, 1, day) for day in (1, 2, 3))
Q = Query("hall", "seat_count", A, C, Context("UTC"))
ROOT = Fact("r", "hall", A, "UTC", "r", "Reported", "seat_count", 10, A, B,
            "DynamicObservation")
NEXT = replace(ROOT, rid="n", evidence="n", known_at=B, valid_from=B,
               valid_to=None, value=11)
LATE = replace(ROOT, rid="l", evidence="l", known_at=C, value=12)


class ReportAuditCycle(unittest.TestCase):
    def setUp(self):
        self.store = Store()
        for row in (ROOT, NEXT, LATE):
            self.store.append(row)
        self.snapshot = pin(self.store)

    def test_one_cut_distinct_outcomes_and_full_receipts(self):
        requests = (("before", Q), ("after", replace(Q, t_valid=B)),
                    ("unsupported", replace(Q, attribute="other")))
        with patch.object(cycle, "audit", wraps=audit) as called:
            report = cycle.audit_cycle(self.store, self.snapshot, C, requests)
        self.assertEqual([c.args for c in called.call_args_list],
                         [(self.store, self.snapshot, q) for _, q in requests])
        self.assertIs(report.snapshot, self.snapshot)
        self.assertEqual(report.known, C)
        self.assertEqual(tuple((e.query_id, e.status) for e in report.entries),
                         (("before", "CONFLICT"), ("after", "NO_CONFLICT_OBSERVED"),
                          ("unsupported", "UNSUPPORTED_OR_STALE")))
        old, new, unsupported = (e.evidence for e in report.entries)
        self.assertEqual(old.reports, (("r", "r", 10), ("l", "l", 12)))
        self.assertEqual(old.bound.result.status, UNKNOWN)
        self.assertIs(old.bound.snapshot, self.snapshot)
        self.assertEqual(old.bound.query, Q)
        self.assertEqual(new.reports, (("n", "n", 11),))
        self.assertEqual(new.bound.result.value, 11)
        self.assertIsNone(unsupported)
        self.assertEqual(tuple(self.store.log), (ROOT, NEXT, LATE))
        self.assertEqual(pin(self.store).contents, self.snapshot.contents)

    def test_missing_and_unresolved_are_not_no_conflict_observed(self):
        store = Store()
        rows = (
            replace(ROOT, rid="u1", evidence="missing", entity="unresolved"),
            replace(ROOT, rid="p1", evidence="p1", entity="partial"),
            replace(ROOT, rid="p2", evidence="missing", entity="partial"),
            replace(ROOT, rid="c1", evidence="c1", entity="conflicting"),
            replace(ROOT, rid="c2", evidence="missing", entity="conflicting", value=12),
        )
        for row in rows:
            store.append(row)
        snapshot = pin(store)
        entities = ("empty", "unresolved", "partial", "conflicting")
        requests = tuple((e, replace(Q, entity=e)) for e in entities)
        report = cycle.audit_cycle(store, snapshot, C, requests)
        expected = (
            ("UNKNOWN_NO_REPORTS", (), (), frozenset(), UNKNOWN),
            ("UNKNOWN_UNRESOLVED", (("u1", "missing", 10),), ("u1",),
             frozenset(), "VALUE"),
            ("UNKNOWN_UNRESOLVED", (("p1", "p1", 10), ("p2", "missing", 10)),
             ("p2",), {"p1"}, "VALUE"),
            ("CONFLICT", (("c1", "c1", 10), ("c2", "missing", 12)),
             ("c2",), {"c1"}, UNKNOWN),
        )
        self.assertEqual(tuple(e.query_id for e in report.entries), entities)
        for entry, (_, query), want in zip(report.entries, requests, expected):
            evidence = entry.evidence
            self.assertEqual((entry.status, evidence.reports, evidence.unresolved,
                              evidence.origins, evidence.bound.result.status), want)
            self.assertIs(evidence.bound.snapshot, snapshot)
            self.assertEqual(evidence.bound.query, query)
        self.assertEqual(tuple(store.log), rows)
        self.assertEqual(pin(store).contents, snapshot.contents)

    def test_stale_pin_does_not_reuse_prior_reports(self):
        requests = (("same", Q),)
        old = cycle.audit_cycle(self.store, self.snapshot, C, requests)
        self.assertEqual(old.entries[0].status, "CONFLICT")
        self.store.append(replace(LATE, rid="future", evidence="future",
                                  known_at=date(2026, 1, 4)))
        with patch.object(cycle, "audit", wraps=audit) as called:
            current = cycle.audit_cycle(self.store, self.snapshot, C, requests)
        called.assert_called_once_with(self.store, self.snapshot, Q)
        self.assertEqual(current.entries,
                         (cycle.Entry("same", "UNSUPPORTED_OR_STALE", None),))
        fresh = cycle.audit_cycle(self.store, pin(self.store), C, requests)
        self.assertEqual(fresh.entries[0].status, "CONFLICT")

    def test_reject_entire_batch_before_any_audit(self):
        cases = ((), (("ok", Q), ("ok", Q)),
                 (("ok", Q), ("wrong-cut", replace(Q, t_known=B))),
                 (("ok", Q), ("pin-override", self.snapshot, Q)),
                 (("ok", Q), ("  ", Q)),
                 tuple((str(i), Q) for i in range(cycle.MAX_QUERIES + 1)))
        with patch.object(cycle, "audit", wraps=audit) as called:
            for requests in cases:
                with self.subTest(requests=len(requests)):
                    with self.assertRaises(ValueError):
                        cycle.audit_cycle(self.store, self.snapshot, C, requests)
            called.assert_not_called()
