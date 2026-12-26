"""Deterministic r6 archive checks. No physical timing or historical replay."""
import copy
import json
import unittest

from reproduction import cellxgene_recheck_cost_history as r3
from reproduction import cellxgene_recheck_physical_history as r4
from reproduction import cellxgene_selector_history as r5
from reproduction import cellxgene_selector_early_exit_history as h


class CellxgeneSelectorEarlyExitHistoryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.blobs=h.read_artifacts()
        cls.data=h.load_artifacts(cls.blobs)
        cls.logical,cls.record,cls.independent=r3.load_artifact_bytes(r3.read_artifacts(h.ROOT))
        r3.validate_record(cls.logical,cls.record,cls.independent)
        cls.prior=(h.ROOT/r5.EVIDENCE/"functional-author.md").read_bytes()
        cls.expected,cls.dispatch=h.check_functional(cls.blobs,cls.data,cls.logical,cls.record,cls.prior)

    def test_full_frozen_audit(self):
        got=h.audit()
        self.assertEqual((got["functional_rows"],got["physical_triplets"],got["timed_requests"],
                          got["matched_numeric_scalars"]),(72,108,82944,5670))
        self.assertEqual(got["passing_CA"],["A_same_valid/suspended"])
        self.assertEqual(got["passing_CB"],[])
        self.assertTrue(got["A_whole_anchor"])
        self.assertFalse(got["B_suspended_anchor"])
        self.assertEqual(got["disposition"],"NO_GO_HOLD")
        self.assertEqual(got["retest"],"PROHIBITED_NOT_RUN")
        self.assertIsNone(got["promotion"])

    def test_artifact_byte_pins_and_source_boundary(self):
        for name in h.ARTIFACT_SHA:
            with self.subTest(name=name):
                wrong=dict(self.blobs);wrong[name]+=b"\n"
                with self.assertRaisesRegex(ValueError,"digest"):h.load_artifacts(wrong)
        wrong=dict(self.blobs);wrong.pop("raw.json")
        with self.assertRaisesRegex(ValueError,"set"):h.load_artifacts(wrong)
        self.assertEqual(h.outside_comparator(self.blobs["old-selector.py"]),
                         h.outside_comparator(self.blobs["new-selector.py"]))
        wrong=self.blobs["new-selector.py"].replace(b"self._receipt = None",b"self._receipt = False",1)
        self.assertNotEqual(h.outside_comparator(self.blobs["old-selector.py"]),h.outside_comparator(wrong))
        with self.assertRaisesRegex(ValueError,"prior author digest"):
            h.check_sources(self.blobs,self.data,self.logical,self.prior+b"\n")

    def test_actual_functional_scope_and_old_new_track_dispatch(self):
        self.assertEqual(sum(x["recheck"]["B"] for x in self.dispatch.values()),24)
        self.assertEqual(sum(x["recheck"]["C"] for x in self.dispatch.values()),24)
        self.assertEqual(sum(x["evaluate"]["B"] for x in self.dispatch.values()),48)
        for mutate in (
            lambda d:d["functional-independent-result.json"]["canonical_rows"][0].__setitem__(4,"DENY"),
            lambda d:d["functional-independent-result.json"]["labels_each"].update(UNKNOWN=0),
            lambda d:d["functional-independent-result.json"]["independent_boundary_counts"].update(exact_typed_cartesian_pairs=16383),
            lambda d:d["functional-independent-result.json"]["totals"].update(old_same_calls=56),
        ):
            bad=copy.deepcopy(self.data)
            mutate(bad)
            with self.assertRaises(ValueError):h.check_functional(self.blobs,bad,self.logical,self.record,self.prior)

    def test_plan_and_raw_guards(self):
        p=self.data["physical-plan.json"];h.check_plan(p,self.logical)
        for mutate in (
            lambda d:d.update(cap=4095), lambda d:d.update(order_seed=0),
            lambda d:d["schedule"][0].update(order="BBB"),
            lambda d:d.update(old_selector_sha256="0"*64),
            lambda d:d.update(early_exit_anchor_cell=h.CELLS[0]),
        ):
            bad=copy.deepcopy(p);mutate(bad)
            with self.assertRaises(ValueError):h.check_plan(bad,self.logical)
        raw=self.data["raw.json"];counts,parents,residual=h.check_raw(raw,self.expected,self.dispatch)
        self.assertEqual((parents,residual),(33714020373,24868371))
        for mutate in (
            lambda d:d["raw"].pop(),lambda d:d["raw"][0].update(status="FAILED"),
            lambda d:d["raw"][0]["C"].__setitem__(15,1),
            lambda d:d["raw"][0]["B"].__setitem__(17,20_000_000_001),
            lambda d:d["preflight"]["dispatch"][h.CELLS[3]]["recheck"].update(B=7),
            lambda d:d["preflight"].update(unknown=0),
            lambda d:d["environment"].update(rss_unit="bytes"),
            lambda d:d.update(elapsed_ns=120_000_000_001),
        ):
            bad=copy.deepcopy(raw);mutate(bad)
            with self.assertRaises(ValueError):h.check_raw(bad,self.expected,self.dispatch)

    def test_independent_gate_receipt_and_index_history(self):
        raw=self.data["raw.json"];counts,parents,residual=h.check_raw(raw,self.expected,self.dispatch)
        h.check_audit(self.data,self.blobs,counts,parents,residual,raw)
        for mutate in (
            lambda d:d["independent-audit.json"].update(retest="PASS"),
            lambda d:d["independent-audit.json"].update(per_cell_pass_CB=[h.CELLS[0]]),
            lambda d:d["independent-audit.json"].update(all_numeric_scalars=5669),
        ):
            bad=copy.deepcopy(self.data);mutate(bad)
            with self.assertRaises(ValueError):h.check_audit(bad,self.blobs,counts,parents,residual,raw)
        with self.assertRaisesRegex(ValueError,"summary value"):r4.compare_dict({"median":.95},{"median":1.0})
        index=json.loads((h.ROOT/"research/architecture_versions/index.json").read_bytes())
        h.check_index(index)
        for mutate in (
            lambda d:d.update(current=h.CANDIDATE),
            lambda d:d["records"][5].update(base_sha="0"*40),
            lambda d:d["records"][6].update(implementation_sha="a"*40),
            lambda d:d["records"][6].update(promotion={}),
            lambda d:d["records"].append(dict(d["records"][6])),
        ):
            bad=copy.deepcopy(index);mutate(bad)
            with self.assertRaises(ValueError):h.check_index(bad)
