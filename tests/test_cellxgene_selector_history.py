"""Deterministic r5 archive checks; no physical timing or historical replay."""
import copy
import json
import unittest

from reproduction import cellxgene_recheck_cost_history as r3
from reproduction import cellxgene_recheck_physical_history as r4
from reproduction import cellxgene_selector_history as h


class CellxgeneSelectorHistoryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.blobs=h.read_artifact_bytes()
        cls.data=h.load_artifacts(cls.blobs)
        cls.logical,cls.record,_=r3.load_artifact_bytes(r3.read_artifacts(h.ROOT))
        cls.expected,cls.dispatch=h.check_functional(cls.blobs,cls.data,cls.logical,cls.record)

    def test_full_frozen_audit(self):
        result=h.audit()
        self.assertEqual(result["functional_rows"],72)
        self.assertEqual(result["physical_triplets"],108)
        self.assertEqual(result["timed_requests"],82944)
        self.assertEqual(result["matched_numeric_scalars"],5670)
        self.assertEqual(result["passing_cells"],["A_same_valid/cone"])
        self.assertTrue(result["anchor_improved"])
        self.assertEqual(result["independent_repeat"],"NOT_RUN")
        self.assertEqual(result["disposition"],"NO_GO_HOLD")

    def test_artifact_byte_pins_and_exact_historical_diff(self):
        for n in h.ARTIFACT_SHA:
            with self.subTest(file=n):
                bad=dict(self.blobs)
                bad[n]+=b"\n"
                with self.assertRaisesRegex(ValueError,"digest"):
                    h.load_artifacts(bad)
        bad=dict(self.blobs)
        bad.pop("raw.json")
        with self.assertRaisesRegex(ValueError,"set"):
            h.load_artifacts(bad)
        docs=h.historical_sources(self.blobs["functional-author.md"])
        self.assertEqual(set(docs),set(h.SOURCE_PINS))
        damaged=self.blobs["functional-author.md"].replace(b"+def _exact_key(case):",
                                                           b"+def _exact_key(other):",1)
        self.assertNotEqual(damaged,self.blobs["functional-author.md"])
        with self.assertRaisesRegex(ValueError,"historical source pin"):
            h.historical_sources(damaged)

    def test_independent_summary_cannot_mask_quality_or_missing_checks(self):
        for change in (
            lambda d:d["functional-independent-result.json"]["labels"].update(UNKNOWN=0),
            lambda d:d["functional-independent-result.json"]["canonical_digest_rows"][0].__setitem__(4,"DENY"),
            lambda d:d["functional-independent-result.json"]["extra_checks"].update(foreign_field=50),
            lambda d:d["functional-input-validation.json"]["source_path_ref_checks"][0].update(byte_match=False),
        ):
            bad=copy.deepcopy(self.data)
            change(bad)
            with self.assertRaises(ValueError):
                h.check_functional(self.blobs,bad,self.logical,self.record)

    def test_fixed_plan_and_order(self):
        plan=self.data["physical-plan.json"]
        h.check_plan(plan,self.logical)
        for change in (
            lambda d:d.update(cap=4095),
            lambda d:d["schedule"][0].update(order="BBB"),
            lambda d:d.update(bootstrap_seed=20261228),
            lambda d:d.update(worker_sha256="0"*64),
            lambda d:d.update(budget_seconds=121),
        ):
            bad=copy.deepcopy(plan)
            change(bad)
            with self.assertRaises(ValueError):
                h.check_plan(bad,self.logical)

    def test_raw_budget_order_coverage_and_unit_guard(self):
        raw=self.data["raw.json"]
        for change in (
            lambda d:d["raw"].pop(),
            lambda d:d["raw"][0].update(status="FAILED"),
            lambda d:d["raw"][0]["A"].__setitem__(14,1),
            lambda d:d["raw"][0]["C"].__setitem__(15,1),
            lambda d:d["raw"][0]["B"].__setitem__(17,20_000_000_001),
            lambda d:d["raw"][0]["C"].__setitem__(11,1),
            lambda d:d["environment"].update(rss_unit="bytes"),
            lambda d:d["preflight"].update(unknown=0),
            lambda d:d.update(elapsed_ns=120_000_000_001),
        ):
            with self.subTest(line=change.__code__.co_firstlineno):
                bad=copy.deepcopy(raw)
                change(bad)
                with self.assertRaises(ValueError):
                    h.check_raw(bad,self.expected,self.dispatch)

    def test_static_independent_gate_and_original_scalar_mismatch(self):
        counts,parents,residual=h.check_raw(self.data["raw.json"],self.expected,self.dispatch)
        bad=copy.deepcopy(self.data)
        bad["physical-independent-audit.json"]["matched_numeric_scalars"]=5669
        with self.assertRaises(ValueError):
            h.check_independent_audit(bad,counts,parents,residual,self.blobs)
        bad=copy.deepcopy(self.data)
        bad["physical-independent-audit.json"]["repeat_physical"]="PASS"
        with self.assertRaises(ValueError):
            h.check_independent_audit(bad,counts,parents,residual,self.blobs)
        with self.assertRaisesRegex(ValueError,"summary value"):
            r4.compare_dict({"median":.99},{"median":1.0})

    def test_profile_receipt_and_accounting(self):
        actual=h.check_profile(self.blobs,self.logical)
        self.assertAlmostEqual(actual["B"]["nativeEvalDeltaMS"],31.699571,places=6)
        self.assertAlmostEqual(actual["B"]["nonNativeRunnerDeltaMS"],12.970183,places=6)
        bad=dict(self.blobs)
        bad["profile-stdout.txt"]=bad["profile-stdout.txt"].replace(b"PREEXEC_HASHES_VERIFIED",b"UNKNOWN")
        with self.assertRaisesRegex(ValueError,"stdout"):
            h.check_profile(bad,self.logical)

    def test_index_and_comparison_table(self):
        index=json.loads((h.ROOT/"research/architecture_versions/index.json").read_bytes())
        h.check_index(index)
        for change in (
            lambda d:d.update(current=h.CANDIDATE),
            lambda d:d["records"][5].update(implementation_sha="a"*40),
            lambda d:d["records"][5].update(promotion={}),
            lambda d:d["records"][4].update(base_sha="0"*40),
            lambda d:d["records"].pop(5),
        ):
            bad=copy.deepcopy(index)
            change(bad)
            with self.assertRaises(ValueError):
                h.check_index(bad)
        table=h.comparison_markdown(self.data["summary"]["cells"])
        doc=(h.ROOT/"research/architecture_versions/candidates"/(h.CANDIDATE+".md")).read_text(encoding="utf-8")
        r4.check_table(doc,table)
        with self.assertRaisesRegex(ValueError,"comparison table"):
            r4.check_table(doc.replace("0.477","0.478"),table)
