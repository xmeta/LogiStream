"""Offline static checks of r4. Never launch a physical benchmark."""
import copy
import json
import unittest

from reproduction import cellxgene_recheck_cost_history as r3
from reproduction import cellxgene_recheck_physical_history as h


class CellxgeneRecheckPhysicalHistoryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.blobs = h.read_artifact_bytes()
        cls.data = h.load_artifacts(cls.blobs)
        cls.logical, cls.record, cls.independent = r3.load_artifact_bytes(r3.read_artifacts(h.ROOT))
        cls.expected = h.expected_streams(cls.logical, cls.record, cls.data["input-checks.json"])

    def test_complete_frozen_record_and_recalculation(self):
        result = h.audit()
        self.assertEqual(result["raw_pairs"], [108, 108])
        self.assertEqual(result["timed_requests"], [55296, 55296])
        self.assertEqual(result["cells"], 9)
        self.assertEqual(result["initial_original_scalars"], 2295)

    def test_all_artifact_byte_pins(self):
        for name in h.ARTIFACT_SHA:
            with self.subTest(name=name):
                bad = dict(self.blobs)
                bad[name] += b"\n"
                with self.assertRaisesRegex(ValueError, "digest"):
                    h.load_artifacts(bad)
        bad = dict(self.blobs)
        bad.pop("repeat-raw.json")
        with self.assertRaisesRegex(ValueError, "set"):
            h.load_artifacts(bad)

    def test_fixed_plan_count_order_and_pins(self):
        a, b = self.data["physical-plan.json"], self.data["repeat-plan.json"]
        for change in (
            lambda x: x.update(cap=4095),
            lambda x: x["schedule"][0].update(order="BA"),
            lambda x: x.update(timed_streams=31),
            lambda x: x.update(worker_sha256="0" * 64),
        ):
            aa = copy.deepcopy(a)
            change(aa)
            with self.assertRaises(ValueError):
                h.check_plans(aa, b, self.logical)
        bb = copy.deepcopy(b)
        bb["pins"]["original_raw"] = "0" * 64
        with self.assertRaises(ValueError):
            h.check_plans(a, bb, self.logical)

    def test_invalid_raw_quality_units_or_budget_are_rejected(self):
        for filename in ("initial-raw.json", "repeat-raw.json"):
            raw = self.data[filename]
            for change in (
                lambda d: d["raw"].pop(),
                lambda d: d["raw"][0].update(order="BA"),
                lambda d: d["raw"][1].update(status="FAILED"),
                lambda d: d["raw"][2]["A"].__setitem__(14, 1),
                lambda d: d["raw"][3]["B"].__setitem__(15, 4097),
                lambda d: d["raw"][4]["B"].__setitem__(16, 7),
                lambda d: d["raw"][0]["A"].__setitem__(17, 20_000_000_001),
                lambda d: d["raw"][0]["B"].__setitem__(11, 1),
                lambda d: d["preflight"].update(unknown=0),
                lambda d: d["environment"].update(rss_unit="byte"),
                lambda d: d.update(elapsed_ns=120_000_000_001),
                lambda d: d.update(stop={"stage": "benchmark"}),
            ):
                with self.subTest(filename=filename, line=change.__code__.co_firstlineno):
                    bad = copy.deepcopy(raw)
                    change(bad)
                    with self.assertRaises(ValueError):
                        h.audit_raw(bad, self.expected)

    def test_recorded_independent_grade_cannot_hide_missing_unknown(self):
        bad = copy.deepcopy(self.data["input-checks.json"])
        bad["before_repeat_separate_grade"]["counts"]["UNKNOWN"] = 0
        with self.assertRaisesRegex(ValueError, "preflight"):
            h.expected_streams(self.logical, self.record, bad)
        bad = copy.deepcopy(self.data["input-checks.json"])
        bad["github_fixed_ref_bytes"][0]["byte_exact"] = False
        with self.assertRaisesRegex(ValueError, "source identity"):
            h.expected_streams(self.logical, self.record, bad)

    def test_summary_reject_mismatched_values_and_nonfinite(self):
        for value in (1.01, float("nan"), float("inf")):
            with self.assertRaisesRegex(ValueError, "summary value"):
                h.compare_dict({"B_A": value}, {"B_A": 1.0})
        with self.assertRaisesRegex(ValueError, "summary fields"):
            h.compare_dict({"B_A": 1.0}, {"B_A": 1.0, "CI": [1, 1]})

    def test_index_and_comparison_table(self):
        index = json.loads((h.ROOT / "research/architecture_versions/index.json").read_bytes())
        h.check_index(index)
        for change in (
            lambda d: d.update(current=h.CANDIDATE),
            lambda d: d["records"][4].update(implementation_sha="a" * 40),
            lambda d: d["records"][4].update(promotion={}),
            lambda d: d["records"][3].update(base_sha="a" * 40),
            lambda d: d["records"].pop(4),
        ):
            bad = copy.deepcopy(index)
            change(bad)
            with self.assertRaises(ValueError):
                h.check_index(bad)
        initial = self.data["initial-recalculation.json"]["per_cell"]
        repeat = self.data["repeat-recalculation.json"]["per_cell"]
        table = h.comparison_markdown(initial, repeat)
        doc = (h.ROOT / "research/architecture_versions/candidates" /
               (h.CANDIDATE + ".md")).read_text(encoding="utf-8")
        h.check_table(doc, table)
        with self.assertRaisesRegex(ValueError, "comparison table"):
            h.check_table(doc.replace("0.410", "0.411"), table)
