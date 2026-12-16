from dataclasses import replace
from datetime import date
import unittest
from unittest.mock import patch

from logistream.core import amc, gkr, gkr_replay
from reproduction import amc_condition_replay_dev as conditioned
from reproduction import amc_conflicting_occurrences_dev as dev


DAY = date(2026, 1, 1)
A = gkr.Query("synthetic", "response_a", DAY, DAY, gkr.Context("UTC"))
B = replace(A, attribute="response_b")


def row(rid, query, value, status):
    return gkr.Fact(rid, query.entity, DAY, "UTC", "same-source", status,
                    query.attribute, value, DAY, None, "DynamicObservation")


RA = row("a", A, "NO_RESPONSE", "Observed")
RB = row("kept", B, "NO_RESPONSE", "Observed")
R1 = row("contra-1", B, "UNOBSERVED", "Unknown")
R2 = replace(R1, rid="contra-2")
ROWS = (RA, RB, R1, R2)


def restore(rows):
    s = gkr.Store()
    for r in rows:
        s.append(replace(r))
    return s


def validate(store, ids=(RB.rid, R1.rid, R2.rid)):
    base = amc.BaseSnapshot.of((r.rid for r in store.log), len(store.log))
    manifest = amc.JobManifest("conflict", base.snapshot_id, base.watermark,
                               "condition-v1", "probe-v1", "equivalence-transform",
                               "periodic-light", 0, amc.Budget(100, 4096, 8))
    items = tuple(amc.DerivedItem(key, amc.Tier.STRUCTURED, origins,
                                 amc.Guarantee.EQUIVALENCE, dev.PROFILE)
                  for key, origins in (("response_a", ("a",)), ("response_b", ids)))
    candidate = amc.Candidate(manifest.digest(), items)
    return (amc.Job(manifest).start(base).stage(candidate, amc.Usage(1, 1, 2))
            .validate(amc.Usage(1, 1, 0)))


class ConflictingOccurrences(unittest.TestCase):
    def setUp(self):
        self.source = restore(ROWS)
        self.pin = gkr_replay.pin(self.source)
        self.job = validate(self.source)

    def inspect(self, rows, budget=8, job=None):
        derived = restore(rows)
        result = dev.check(self.source, self.pin, derived, A, B, budget, job or self.job)
        self.assertEqual(tuple(self.source.log), ROWS)
        self.assertEqual(tuple(derived.log), rows)
        return result

    def test_keeps_both_objections_not_just_conflict(self):
        for equivalent in (ROWS, ROWS[:-1], (RA, RB, R2)):
            d = restore(equivalent)
            self.assertEqual(gkr.evaluate(d, A).value, "NO_RESPONSE")
            self.assertEqual((gkr.evaluate(d, B).status, gkr.evaluate(d, B).value),
                             (gkr.UNKNOWN, None))
        self.assertIs(self.inspect(ROWS), dev.Result.MATCH)
        for dropped in (ROWS[:-1], (RA, RB, R2)):
            self.assertIs(self.inspect(dropped), dev.Result.MISMATCH)
        # A truthful-looking mapping still cannot excuse actual derived omission.
        self.assertIs(self.inspect(ROWS[:-1], job=validate(self.source, ("kept", "contra-1"))),
                      dev.Result.MISMATCH)

    def test_same_display_changed_id_content_order_or_mapping(self):
        variants = ((RA, RB, R1, replace(R2, rid="substitute")),
                    (RA, RB, R1, replace(R2, value="NO_RESPONSE", status="Observed")),
                    (RA, RB, R2, R1))
        for rows in variants:
            self.assertEqual(gkr.evaluate(restore(rows), B).status, gkr.UNKNOWN)
            self.assertIs(self.inspect(rows), dev.Result.MISMATCH)
        self.assertIs(self.inspect(ROWS, job=validate(self.source, ("kept", "contra-1"))),
                      dev.Result.MISMATCH)

    def test_absence_eligible_nonconflict_and_uncheckable_are_not_conflict(self):
        for rows, expected in (((RA,), dev.Result.NO_B_RECORD),
                               ((RA, RB), dev.Result.NO_B_CONFLICT),
                               ((RA, R1), dev.Result.NO_B_CONFLICT)):
            s = restore(rows)
            self.assertIs(dev.check(s, gkr_replay.pin(s), restore(rows), A, B, 8, self.job),
                          expected)
        self.assertIs(self.inspect(ROWS, 2), dev.Result.UNCHECKABLE)
        self.assertIs(self.inspect(ROWS, 3), dev.Result.MATCH)
        self.assertIs(dev.check(self.source, gkr_replay.pin(restore(ROWS)), restore(ROWS),
                                A, B, 8, self.job), dev.Result.UNCHECKABLE)
        self.assertIs(self.inspect((RB, R1, R2)), dev.Result.MISMATCH)

    def test_shared_log_is_not_a_second_reconstruction(self):
        shared = restore(ROWS)
        shared.log = self.source.log
        with patch.object(gkr_replay, "pin", side_effect=AssertionError("must not pin")):
            self.assertIs(dev.check(self.source, self.pin, shared, A, B, 8, self.job),
                          dev.Result.UNCHECKABLE)
        self.assertIs(self.inspect(ROWS), dev.Result.MATCH)

    def test_row_cap_precedes_pin_or_replay_on_either_side(self):
        limit_rows = (*ROWS, *(replace(R2, rid=f"limit-{i}")
                               for i in range(conditioned.MAX_ROWS - len(ROWS))))
        limit = restore(limit_rows)
        pin = gkr_replay.pin(limit)
        job = validate(limit, tuple(r.rid for r in limit_rows[1:]))
        self.assertIs(dev.check(limit, pin, restore(limit_rows), A, B, conditioned.MAX_SCAN, job),
                      dev.Result.MATCH)
        oversized = restore((*limit_rows, replace(R2, rid="over-limit")))
        with patch.object(gkr_replay, "pin", side_effect=AssertionError("must not pin")), \
             patch.object(gkr_replay, "bind", side_effect=AssertionError("must not replay")):
            for left, right in ((self.source, oversized), (oversized, self.source)):
                self.assertIs(dev.check(left, self.pin, right, A, B, 8, self.job),
                              dev.Result.UNCHECKABLE)
