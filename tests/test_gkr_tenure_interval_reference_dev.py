"""Synthetic explicit-interval reference; the event-only engine is unchanged."""
from dataclasses import replace
from datetime import date
import unittest

from reproduction.gkr_tenure_interval_reference_dev import Span, union_days
from tests import test_gkr as gkr_fixture


def day(n):
    return date(2024, 1, n)


_A = Span("w", "src-a", "r1", day(1), day(4), day(4), True)
_B = Span("w", "src-b", "r1", day(3), day(6), day(6), True)
_C = Span("w", "src-a", "r2", day(8), day(10), day(10), True)
_ROWS = (_C, _B, _A, _A)
_SOURCES = frozenset({"src-a", "src-b"})


class TenureIntervalReferenceTests(unittest.TestCase):
    def test_union_cut_and_source_record_keys(self):
        days, spans, keys = union_days(_ROWS, "w", _SOURCES, day(11), day(11))
        self.assertEqual(days, 7)
        self.assertEqual(spans, ((day(1), day(6)), (day(8), day(10))))
        self.assertEqual(keys, (("src-a", "r1"), ("src-a", "r2"), ("src-b", "r1")))
        self.assertEqual(gkr_fixture.ref_tenure(
            tuple((r.start, r.end) for r in _ROWS), day(11)), days)
        self.assertEqual([n for lo, hi in spans for n in range(lo.day, hi.day)],
                         [1, 2, 3, 4, 5, 8, 9])
        self.assertEqual(union_days(_ROWS, "w", _SOURCES, day(4), day(11)),
                         (3, ((day(1), day(4)),), (("src-a", "r1"), ("src-b", "r1"))))

    def test_rejects_unconfirmed_conflicting_or_unscoped_input(self):
        bad_rows = (
            replace(_A, confirmed=False), replace(_A, start=day(4)),
            replace(_A, end=None), replace(_A, known_at=day(12)),
            replace(_A, subject="other"), replace(_A, source="unlisted"),
            replace(_A, end=day(5)),
        )
        for row in bad_rows:
            with self.subTest(row=row), self.assertRaises(ValueError):
                union_days(_ROWS + (row,), "w", _SOURCES, day(11), day(11))
        bad_id_cases = (
            ((_A,), "w", "src-a"),
            ((replace(_A, source="src"),), "w", "src-a"),
            ((_A,), "w", frozenset()),
            ((_A,), "w", frozenset({"src-a", 1})),
            ((replace(_A, source="src"),), "w", frozenset({"src-a"})),
            ((_A,), "", _SOURCES),
            ((replace(_A, subject=1),), "w", _SOURCES),
            ((replace(_A, source=1),), "w", _SOURCES),
            ((replace(_A, record=1),), "w", _SOURCES),
        )
        for rows, subject, sources in bad_id_cases:
            with self.subTest(rows=rows, subject=subject, sources=sources):
                with self.assertRaises(ValueError):
                    union_days(rows, subject, sources, day(11), day(11))

    def test_event_only_engine_still_rejects_overlapping_hires(self):
        g = gkr_fixture
        store = g.stores()
        for rid, kind, n in (("h1", "hire", 1), ("h2", "hire", 3), ("l1", "leave", 4),
                             ("l2", "leave", 6), ("h3", "hire", 8), ("l3", "leave", 10)):
            store.append(g.ev(rid, "w", kind, day(n)))
        store.append(g.Completeness(**g.hdr("c", "w", day(11)),
                                     kinds=("hire", "leave"), through=day(11)))
        before = tuple(store.log)
        result = g.evaluate(store, g.q("w", "tenure", day(11)))
        self.assertEqual((result.status, result.reason),
                         (g.UNKNOWN, "hire while employed: h2"))
        self.assertEqual(tuple(store.log), before)
