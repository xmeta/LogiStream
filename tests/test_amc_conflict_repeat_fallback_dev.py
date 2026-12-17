from dataclasses import replace
from unittest import TestCase
from unittest.mock import patch
from logistream.core import amc, gkr, gkr_replay
from reproduction import amc_conflict_repeat_dev as dev

F = gkr.Fact("kept", "synthetic", dev.D0, "UTC", "same-source", "Observed",
             "response_b", "NO_RESPONSE", dev.D0, None, "DynamicObservation")
G = gkr.Fact("contra", "synthetic", dev.D0, "UTC", "same-source", "Unknown",
             "response_b", "UNOBSERVED", dev.D0, None, "DynamicObservation")
W = gkr.Retraction("withdraw", "synthetic", dev.D1, "UTC", "same-source", "Observed", "contra")
RAW = (F, G, W)

def job(ids, *, raw=RAW, policy="fixed", operator="probe", epistemic="Unknown"):
    base = amc.BaseSnapshot.of((row.rid for row in raw), len(raw))
    manifest = amc.JobManifest("repeat", base.snapshot_id, len(raw), policy, operator,
                               "equivalence-transform", "periodic-light", 0,
                               amc.Budget(100, 4096, 8))
    item = amc.DerivedItem("response_b", amc.Tier.STRUCTURED, ids,
                          amc.Guarantee.EQUIVALENCE, dev.PROFILE, epistemic=epistemic)
    return amc.Job(manifest).start(base).stage(
        amc.Candidate(manifest.digest(), (item,)), amc.Usage(1, 1, 1)
    ).validate(amc.Usage(1, 1, 0))

class RepeatFallbackTests(TestCase):
    def test_two_distinct_reconstructions_and_origins(self):
        source = dev.restore(RAW)
        first = dev.c1(RAW)
        self.assertEqual(first, (G, F, W))
        self.assertEqual(dev.c2(first), (F, G, W))
        # Conversely named presentation orders both preserve the two facts.
        for formatted in (first, RAW):
            disposition, answers = dev.compare(source, gkr_replay.pin(source), formatted,
                                               job(("kept", "contra", "withdraw")))
            self.assertEqual(disposition, "READY")
            self.check_raw_answers(answers)

    def check_raw_answers(self, answers):
        a, b = answers
        self.assertEqual((a.trust, b.trust), ("Unknown", "Observed"))
        self.assertEqual((a.status, a.value, a.reason, a.deps),
                         ("UNKNOWN", None, "conflicting response_b: contra, kept", ()))
        self.assertEqual((b.status, b.value, frozenset(b.deps), len(b.deps)),
                         ("VALUE", "NO_RESPONSE", frozenset(("kept", "withdraw")), 2))

    def test_structural_pass_cannot_lose_conflict_or_withdrawal(self):
        source = dev.restore(RAW)
        for dropped in ("contra", "withdraw"):
            with self.subTest(dropped=dropped):
                older = tuple(r for r in RAW if r.rid != dropped)
                structural = job(tuple(r.rid for r in older))
                self.assertIs(structural.state, amc.State.VALIDATED)
                self.assertEqual(structural.visible_items(), ())
                for rows, j in ((older, structural), (older, job(("kept", "contra", "withdraw"))),
                                (RAW, structural)):
                    disposition, result = dev.compare(source, gkr_replay.pin(source), rows, j)
                    self.assertEqual(disposition, "ORIGINAL")
                    self.check_raw_answers(result)
                result = dev.compare(None, gkr_replay.pin(source), older, structural)
                self.assertEqual(result, ("UNKNOWN", ()))

    def test_only_second_stage_defect_cannot_be_hidden(self):
        source = dev.restore(RAW)
        pin = gkr_replay.pin(source)
        first = dev.c1(RAW)
        structural = job(("kept", "contra", "withdraw"))
        with patch.object(dev, "c2", return_value=(F, G)) as fold:
            disposition, result = dev.compare(source, pin, first, structural)
            fold.assert_called_once_with(first)
        self.assertEqual(disposition, "ORIGINAL")
        self.check_raw_answers(result)
        with patch.object(dev, "c2", wraps=dev.c2) as fold:
            self.assertEqual(dev.compare(source, pin, (F, W), structural)[0], "ORIGINAL")
            fold.assert_not_called()
        source.append(gkr.Retraction("later", "synthetic", dev.D1, "UTC", "same-source",
                                     "Observed", "kept"))
        self.assertEqual(dev.compare(source, pin, first, structural), ("UNKNOWN", ()))

    def test_epistemic_and_version_drift_are_not_authorized_by_structural_pass(self):
        source = dev.restore(RAW)
        pin = gkr_replay.pin(source)
        first = dev.c1(RAW)
        for changed in ({"epistemic": "Probabilistic"}, {"policy": "fixed-v2"},
                        {"operator": "probe-v2"}):
            with self.subTest(changed=changed):
                structural = job(("kept", "contra", "withdraw"), **changed)
                self.assertIs(structural.state, amc.State.VALIDATED)
                disposition, result = dev.compare(source, pin, first, structural)
                self.assertEqual(disposition, "ORIGINAL")
                self.check_raw_answers(result)

    def test_independent_cuts_keep_same_label_distinct_opposition(self):
        extra = replace(G, rid=dev.EXTRA)
        raw = (F, G, extra, W)
        source = dev.restore(raw)
        pin = gkr_replay.pin(source)
        first = dev.c1(raw)
        all_ids = tuple(r.rid for r in raw)
        proof = job(all_ids, raw=raw)
        status, result = dev.compare(source, pin, first, proof)
        self.assertEqual(status, "READY")
        a, b = result
        self.assertEqual((a.status, a.value, a.trust, a.reason, a.deps),
                         ("UNKNOWN", None, "Unknown",
                          "conflicting response_b: contra, contra-copy, kept", ()))
        self.assertEqual((b.status, b.value, b.trust, b.reason, b.deps),
                         ("UNKNOWN", None, "Unknown",
                          "conflicting response_b: contra-copy, kept", ("withdraw",)))
        self.assertEqual({r.rid: r.evidence for r in source.log},
                         {r: "same-source" for r in all_ids})
        self.assertEqual(source.log[-1].target, "contra")
        diminished = tuple(r for r in first if r.rid != dev.EXTRA)
        for missing in (False, True):
            with patch.object(dev, "c2", return_value=dev.c2(diminished) if missing else dev.c2(first)):
                self.assertEqual(dev.compare(source, pin, first if missing else diminished, proof),
                                 ("ORIGINAL", result))
        self.assertEqual(dev.compare(None, pin, first, proof), ("UNKNOWN", ()))

    def test_bad_owner_or_unbounded_log_is_unknown_without_scanning(self):
        source = dev.restore(RAW)
        good = gkr_replay.pin(source)
        another = dev.restore(RAW)
        first = dev.c1(RAW)
        structural = job(("kept", "contra", "withdraw"))
        with patch.object(dev, "_qualified", side_effect=AssertionError("must not scan")):
            for pin in (replace(good, owner=None), replace(good, owner=3), gkr_replay.pin(another)):
                self.assertEqual(dev.compare(source, pin, first, structural), ("UNKNOWN", ()))
            for broken in (tuple(RAW), None, list(RAW) * 10):
                source.log = broken
                self.assertEqual(dev.compare(source, good, first, structural), ("UNKNOWN", ()))
