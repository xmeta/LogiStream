import contextlib
import io
import json
import unittest
from unittest.mock import patch

from reproduction import audit_registry_claims as audit


class RegistryClaimAuditTests(unittest.TestCase):
    def test_33_exact_with_six_dimensions(self):
        rows = audit.inspect(audit.ROOT)
        self.assertEqual(len(rows), 33)
        self.assertEqual(sum(len(row["version_identity"]["direct_evidence"])
                             for row in rows.values()), 30)
        for row in rows.values():
            self.assertEqual(set(row), {"theory", "numerical", "version_identity",
                                        "external_replication", "decision", "unverified"})
            self.assertEqual(row["decision"]["claim_acceptance"], "NOT_INFERRED")
            self.assertFalse(row["unverified"]["full_paper_coverage"])

    def test_delta_keeps_per_edit_and_bulk_direction(self):
        x = audit.inspect(audit.ROOT, "LS-DELTA")["LS-DELTA"]
        self.assertEqual(x["decision"]["claim_status"], "SUPPORTED")
        self.assertEqual(x["decision"]["component_status"], "NOT_ADOPTED")
        self.assertEqual(x["numerical"]["artifact"], "results/release-delta-v1.json")
        for m, positives, vals in (("per_edit", (1834, 923), ((1719.74, 137.44), (492.14, 86.80))),
                                   ("bulk", (2039, 1003), ((76.99, 129.33), (40.81, 81.28)))):
            for g, n, p, (base, sparse) in zip(("envo", "pato"), (74304, 43968), positives, vals):
                row = x["numerical"]["summary"][m][g]
                self.assertEqual((row["n"], row["positive"], row["baseline_ms"], row["sparse_ms"]),
                                 (n, p, base, sparse))
                self.assertEqual((row["at_most_one_third"], row["time_above_five_fourths"]),
                                 (6, 0) if m == "per_edit" else (0, 6))

    def test_order_rep_is_not_external_or_general(self):
        x = audit.inspect(audit.ROOT, "LS-ORDER-REP")["LS-ORDER-REP"]
        self.assertEqual(x["external_replication"]["state"], "REPORTED_SAME_AUTHOR_NOT_EXTERNAL")
        self.assertEqual(x["numerical"]["selector"],
                         {"method": "position", "novel": True, "cells": ["H1", "H2", "N"]})
        for cell in ("H1", "H2", "N"):
            y = x["numerical"]["summary"][cell]
            n = 14720 if cell == "N" else 7360
            self.assertEqual(y["normalized"], {"n": n, "correct": 0 if cell == "N" else n,
                                               "applied": 0 if cell == "N" else n})
            self.assertEqual(y["without_normalization"], {"n": n, "correct": 0, "applied": 0})

    def test_position_filter_does_not_reshape_other_methods_as_position(self):
        data = json.loads((audit.ROOT / "results/binding-replication-v1.json").read_bytes())
        baseline = audit.order_position_withheld(data)
        for row in data["rows"]:
            if row["method"] != "position" or not row["novel"]:
                row["correct"] = row["n"] + 1
        self.assertEqual(audit.order_position_withheld(data), baseline)
        positive = next(r for r in data["rows"] if r["method"] == "position" and r["novel"]
                        and r["normalized"] and r["cell"] == "H1")
        positive["correct"] -= 1
        self.assertEqual(audit.order_position_withheld(data)["H1"]["normalized"]["correct"], 7359)

    def test_plan_unknown_execution_and_component_acceptance_not_promoted(self):
        rows = audit.inspect(audit.ROOT)
        self.assertEqual(rows["LS-HME"]["version_identity"]["direct_evidence"][0]["kind"], "PLAN")
        self.assertEqual(rows["LS-HME"]["numerical"]["state"], "UNKNOWN")
        self.assertTrue(all(a["execution_commit"] is None and a["version_source"] == "UNRECORDED"
                            for a in rows["LS-DEPTH"]["version_identity"]["direct_evidence"][0]["artifacts"]))
        self.assertEqual(rows["LS-LOJBAN-EFFECT"]["decision"]["component_status"], "ACCEPTED")
        self.assertEqual(rows["LS-LOJBAN-EFFECT"]["decision"]["claim_status"], "UNRESOLVED")
        self.assertEqual(rows["LS-LOJBAN-EFFECT"]["decision"]["claim_acceptance"], "NOT_INFERRED")

    def test_unrelated_edge_or_plan_rejected_even_when_shape_matches(self):
        data = json.loads((audit.ROOT / "research/registry.json").read_bytes())
        experiments = {e["id"]: e for e in data["experiments"]}
        with self.assertRaisesRegex(ValueError, "not a direct"):
            audit.detail(audit.ROOT, "LS-ORDER-REP", ["E-BINDING"], experiments)
        experiments["E-BINDREP"]["kind"] = "PLAN"
        with self.assertRaisesRegex(ValueError, "plan cannot"):
            audit.detail(audit.ROOT, "LS-ORDER-REP", ["E-BINDREP"], experiments)

    def test_scoped_report_coordinates_are_not_interchangeable(self):
        data = json.loads((audit.ROOT / "research/registry.json").read_bytes())
        evidence = {r["id"]: r for r in data["experiments"]}
        with self.assertRaisesRegex(ValueError, "not a direct"):
            audit.report_locators(audit.ROOT,
                [{"evidence": "E-FRONTIER", "first_line": 26, "last_line": 36}],
                ["E-STAGEC"], evidence)
        with self.assertRaisesRegex(ValueError, "line range"):
            audit.report_locators(audit.ROOT,
                [{"evidence": "E-HME", "first_line": 68, "last_line": 68}], ["E-HME"], evidence)
        evidence["E-FRONTIER"]["blob_sha"] = "0" * 40
        with self.assertRaisesRegex(ValueError, "report blob mismatch"):
            audit.report_locators(audit.ROOT,
                [{"evidence": "E-FRONTIER", "first_line": 26, "last_line": 36}],
                ["E-FRONTIER"], evidence)

    def test_high_risk_labels_distinguish_outcomes_and_denominators(self):
        rows = audit.inspect(audit.ROOT)
        for claim, tags in {
            "LS-FRONTIER": ("全判定一致", "誤受理0", "最大Python heap＋固定テンソル", "1.163", "RSS"),
            "LS-DEPTH": (".843", "−1.09ポイント", "UNRESOLVED", "実時間"),
            "LS-INPUT-EQUIVALENCE": ("76/76", "12負例は棄権", "IR64/64", "192/192", "448", "Datalog"),
            "LS-TRANSFER": ("追試内の同じ600問", "旧文法32→拡張497", "初回走行からの時系列比較ではない"),
            "LS-ROWS": ("5/6に対し0/6", "1.362", "外部受信者の再照合は計時外"),
            "LS-ORDER": ("位置方式", "補正後も130棄権", "未使用構文の追試でない"),
        }.items():
            with self.subTest(claim=claim):
                scope = rows[claim]["theory"]["scope_note"]
                self.assertTrue(all(tag in scope for tag in tags))
                self.assertEqual(rows[claim]["numerical"]["state"], "UNKNOWN")

    def test_output_and_wrong_registry_rejected_at_cli(self):
        with patch("sys.argv", ["audit", "--claim", "LS-DELTA"]), contextlib.redirect_stdout(io.StringIO()) as out:
            self.assertEqual(audit.main(), 0)
        self.assertEqual(set(json.loads(out.getvalue())), {"LS-DELTA"})
        with patch.object(audit, "SCOPES_SHA256", "0" * 64):
            with self.assertRaisesRegex(ValueError, "unreviewed claim scopes"):
                audit.inspect(audit.ROOT)
        with patch.object(audit, "REGISTRY_BLOB", "0" * 40), contextlib.redirect_stderr(io.StringIO()) as err:
            with patch("sys.argv", ["audit"]):
                self.assertEqual(audit.main(), 1)
        self.assertIn("blob mismatch", err.getvalue())
