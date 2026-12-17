from dataclasses import replace
from datetime import date
from unittest import TestCase

from logistream.core.gkr import Context, Fact, Query, Retraction, Store
from logistream.core.gkr_replay import pin
from reproduction.amc_report_audit_dev import audit
from reproduction.amc_report_lineage_dev import trace, recheck

A, B, C = (date(2026, 1, i) for i in (1, 2, 3))
ROOT = Fact("root", "hall", A, "UTC", "root", "Reported", "seat_count", 10, A, None, "DynamicObservation")
COPY = replace(ROOT, rid="copy", evidence="root")
RELAY = replace(ROOT, rid="relay", evidence="copy")
SIDE = replace(ROOT, rid="side", evidence="root")


def store(*rows):
    out = Store()
    for row in rows:
        out.append(row)
    return out


def query_at(day):
    return Query("hall", "seat_count", A, day, Context("UTC"))


def withdrawal(target):
    return Retraction("w", "hall", C, "UTC", "notice", "Observed", target)


class Lineage(TestCase):
    def test_root_and_middle_withdrawal(self):
        for target in ("root", "copy"):
            s = store(ROOT, COPY, RELAY, SIDE)
            old = pin(s)
            early = trace(s, old, query_at(A))
            self.assertIn(("relay", "root", ("relay", "copy", "root"), "SUPPORTED"), early.lineage)
            self.assertEqual(early.supported_roots, ("root",))
            self.assertEqual(early.base.unresolved, ("relay",)) # direct-only interface unchanged
            checked = recheck(s, old, query_at(A), early)
            self.assertIsNotNone(checked)
            self.assertEqual(checked.lineage, early.lineage)
            self.assertIsNotNone(checked.base.bound.result)
            s.append(withdrawal(target)); current = pin(s)
            self.assertIsNone(trace(s, old, query_at(C)))
            self.assertIsNone(recheck(s, current, query_at(C), early))
            late = trace(s, current, query_at(C))
            self.assertIn(("relay", "root", ("relay", "copy", "root"), "RETIRED"), late.lineage)
            self.assertIn(("side", "root", ("side", "root"), "RETIRED" if target == "root" else "SUPPORTED"), late.lineage)
            self.assertEqual(late.supported_roots, () if target == "root" else ("root",))
            self.assertEqual(late.base.bound.result.value, 10)
            if target == "copy":
                self.assertIsNotNone(recheck(s, current, query_at(C), late))
                resurrected = tuple(
                    (*row[:3], "SUPPORTED") if row[0] == "relay" else row
                    for row in late.lineage
                )
                self.assertIsNone(recheck(s, current, query_at(C), replace(late, lineage = resurrected)))
            single = audit(s, current, query_at(C))
            self.assertEqual(late.base, replace(single, bound=late.base.bound))
            bool_copy = replace(late, base=replace(late.base, conflict=0))
            self.assertIsNone(recheck(s, current, query_at(C), bool_copy))
    def test_future_and_same_value_other_source(self):
        distinct = replace(ROOT, rid="new", evidence="new", known_at=B)
        s = store(ROOT, COPY, RELAY, distinct, withdrawal("root"))
        z = pin(s); old = trace(s, z, query_at(A)); new = trace(s, z, query_at(C))
        self.assertEqual(old.supported_roots, ("root",))
        self.assertEqual(new.supported_roots, ("new",))
        forged = tuple(
            ("relay", "new", ("relay", "new"), "SUPPORTED") if row[0] == "relay" else row
            for row in new.lineage
        )
        self.assertIsNone(recheck(s, z, query_at(C), replace(new, lineage=forged)))
        alien = store(ROOT, COPY, RELAY, distinct, withdrawal("root")); asp = pin(alien)
        self.assertIsNone(recheck(alien, asp, query_at(C), new))
        # Forward citation is never promoted by an eventual matching label.
        s = store(replace(COPY, evidence="new"), distinct)
        self.assertIsNone(trace(s, pin(s), query_at(A)).lineage[0][1])
        self.assertIsNone(trace(s, pin(s), query_at(C)).lineage[0][1])
    def test_unsupported_paths(self):
        rows = (replace(RELAY, rid="missing", evidence="absent"),
              replace(RELAY, rid="x", evidence="y"), replace(RELAY, rid="y", evidence="x"),
              replace(COPY, rid="different", value=11),
              replace(COPY, rid="different-span", valid_to=B),
              replace(COPY, rid="other", entity="outside", evidence="other"),
              replace(COPY, rid="cross-entity", evidence="other"))
        s = store(ROOT, *rows); z = trace(s, pin(s), query_at(A))
        self.assertEqual(tuple(rid for rid, root, _, status in z.lineage if root is None),
                         ("missing", "x", "y", "different", "different-span", "cross-entity"))
        self.assertEqual(z.supported_roots, ("root",))

    def test_longest_allowed_path_has_sixty_four_records(self):
        rows = [ROOT]
        for index in range(1, 64):
            rows.append(replace(COPY, rid=f"copy-{index}", evidence=rows[-1].rid))
        owner = store(*rows)
        snapshot = pin(owner)
        traced = trace(owner, snapshot, query_at(A))
        self.assertEqual(
            traced.lineage[-1],
            (rows[-1].rid, ROOT.rid, tuple(row.rid for row in reversed(rows)), "SUPPORTED"),
        )
        self.assertEqual(traced.supported_roots, (ROOT.rid,))
        self.assertIsNotNone(recheck(owner, snapshot, query_at(A), traced))
        owner.append(replace(COPY, rid="copy-64", evidence=rows[-1].rid))
        self.assertIsNone(trace(owner, pin(owner), query_at(A)))
