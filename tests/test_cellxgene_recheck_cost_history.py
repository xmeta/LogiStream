"""Check frozen artifacts; never run the current implementation for old tick counts."""
import copy
import json
import unittest
from unittest.mock import patch

from reproduction import cellxgene_recheck_cost_history as h


class CellxgeneRecheckCostHistoryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.blobs = h.read_artifacts(h.ROOT)
        cls.plan, cls.record, cls.independent = h.load_artifact_bytes(cls.blobs)

    def test_frozen_record_count_and_quality(self):
        summaries = h.validate_record(self.plan, self.record, self.independent)
        self.assertEqual(len(summaries), 9)
        self.assertEqual(len(self.record["rows"]), 72)
        self.assertTrue(all(row["exact_outcome"] for row in self.record["rows"]))
        self.assertEqual(h.sha(h.canonical(self.record["rows"])), h.ROWS_SHA)

    def test_exact_artifact_hash_pin(self):
        for name in h.ARTIFACT_SHA:
            with self.subTest(name=name):
                bad = dict(self.blobs)
                bad[name] += b"\n"
                with self.assertRaises(ValueError):
                    h.load_artifact_bytes(bad)

    def test_plan_mutation(self):
        for mutate in (
            lambda p: p.update(cap=4095),
            lambda p: p["sequences"]["A_same_valid"].__setitem__(0, "new_worm_female"),
        ):
            plan = copy.deepcopy(self.plan)
            mutate(plan)
            with self.assertRaises(ValueError):
                h.validate_record(plan, self.record, self.independent)

    def test_row_mutations(self):
        unknown = next(i for i, x in enumerate(self.record["rows"]) if x["expected"] == "UNKNOWN")
        fallback = next(i for i, x in enumerate(self.record["rows"]) if x["fallback"] is not None)
        for mutate in (
            lambda r: r["rows"][0].update(position=2),
            lambda r: r["rows"][0]["baseline"].update(binding_sha256="0" * 64),
            lambda r: r["rows"][0]["baseline"]["deny"]["ids"].append(19),
            lambda r: r["rows"][unknown]["trial"].update(allow={"status": "VERIFIED", "kind": "proof", "ids": [0]}),
            lambda r: r["rows"][fallback]["fallback"].update(used=4097),
            lambda r: r["rows"][fallback].update(trial_total_used=4097),
            lambda r: r["summaries"][0].update(trial_ticks=0),
        ):
            record = copy.deepcopy(self.record)
            mutate(record)
            with self.assertRaises(ValueError):
                h.validate_record(self.plan, record, self.independent)

    def test_direct_execute_checks_worker_before_dispatch(self):
        # Missing source data must not hide the earlier artifact-integrity gate.
        # No child process is launched even through the direct API.
        for name in ("producer_runner.py", "independent_runner.py"):
            with self.subTest(worker=name):
                bad = dict(self.blobs)
                bad[name] += b"\n"
                with patch.object(h.subprocess, "run") as dispatch:
                    with self.assertRaisesRegex(ValueError, name.replace(".", r"\.") + " digest"):
                        h.execute_pinned(self.plan, self.record, self.independent, bad, {})
                    dispatch.assert_not_called()

    def test_direct_execute_checks_parsed_input_before_dispatch(self):
        for field in ("plan", "record", "independent"):
            with self.subTest(field=field):
                values = {"plan": self.plan, "record": self.record,
                          "independent": self.independent}
                changed = copy.deepcopy(values[field])
                changed["unexpected"] = True
                values[field] = changed
                with patch.object(h.subprocess, "run") as dispatch:
                    with self.assertRaisesRegex(ValueError, "parsed artifact mismatch"):
                        h.execute_pinned(values["plan"], values["record"],
                                         values["independent"], self.blobs, {})
                    dispatch.assert_not_called()

    def test_direct_source_database_checks_plan_before_git(self):
        bad = copy.deepcopy(self.plan)
        bad["cap"] -= 1
        with patch.object(h, "git_bytes") as git:
            with self.assertRaisesRegex(ValueError, "plan pin"):
                h.source_database(h.ROOT, bad)
            git.assert_not_called()

    def test_candidate_remains_proposal(self):
        index = json.loads((h.ROOT / "research/architecture_versions/index.json").read_bytes())
        r3 = [x for x in index["records"] if x["id"] == "LSA-0-candidate-001-r3"]
        self.assertEqual(len(r3), 1)
        self.assertEqual(r3[0], {
            "id": "LSA-0-candidate-001-r3", "kind": "candidate", "status": "PROPOSED",
            "parent": "LSA-0", "base_sha": h.FIXED_MAIN, "implementation_sha": None,
            "path": "candidates/LSA-0-candidate-001-r3.md", "promotion": None})
        self.assertNotEqual(index["current"], r3[0]["id"])
