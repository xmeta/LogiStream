"""Normal-discovery checks for the non-adopting development evidence index."""
import copy
import json
from pathlib import Path
import unittest

from reproduction import verify_development_evidence as evidence

ROOT = Path(__file__).resolve().parents[1]


class DevelopmentEvidenceTests(unittest.TestCase):
    def setUp(self):
        self.data = json.loads((ROOT / evidence.PATH).read_bytes())

    def test_fixed_public_index(self):
        evidence.check(ROOT)
        self.assertEqual({(r["pr"], r["issue"]) for r in self.data["rows"]},
                         {(pr, issue) for pr, issue in evidence.ISSUES.items()})

    def test_parent_or_performance_never_promoted(self):
        for field, value, message in (("parent_acceptance","ACCEPTED","parent acceptance"),
                                      ("performance","SUPPORTED","performance"),
                                      ("record","RESULT","limited result")):
            with self.subTest(field=field):
                wrong = copy.deepcopy(self.data)
                wrong["rows"][0][field] = value
                with self.assertRaisesRegex(ValueError, message):
                    evidence.validate(wrong)

    def test_no_adoption_via_aud10_or_borrowed_test(self):
        for axis, field, value, message in (
            ("decision","state","ACCEPTED","axis state"),
            ("reproduction","state","VERIFIED_EXTERNALLY","axis state"),
            ("theory","ref","tests/test_unrelated_dev.py","locator scope"),
        ):
            wrong = copy.deepcopy(self.data)
            wrong["rows"][0]["aud10"][axis][field] = value
            with self.assertRaisesRegex(ValueError, message):
                evidence.validate(wrong)

    def test_wrong_parent_duplicate_unintegrated(self):
        for action in ("wrong_parent", "duplicate", "not_integrated"):
            wrong = copy.deepcopy(self.data)
            if action == "wrong_parent":
                wrong["rows"][0]["issue"] = 999
            elif action == "duplicate":
                wrong["rows"].append(wrong["rows"][0])
            else:
                wrong["rows"][0]["pr"] = 999
            with self.assertRaisesRegex(ValueError, "unique PR"):
                evidence.validate(wrong)

    def test_offline_check_rejects_unreviewed_evidence_digest(self):
        from unittest.mock import patch
        with patch.object(evidence, "PIN", "0"*64):
            with self.assertRaisesRegex(ValueError, "unreviewed"):
                evidence.check(ROOT)

    def test_offline_shape_does_not_authenticate_updated_locators_or_notes(self):
        # This is the update-time boundary: a structurally valid edit still
        # needs human verification against the merged PR and source evidence.
        edited = copy.deepcopy(self.data)
        row = edited["rows"][0]
        row["reviewed_head"] = "a" * 40
        row["files"][next(iter(row["files"]))] = "b" * 40
        row["pr_runs"]["Reference CI"] = max(row["pr_runs"].values()) + 1
        row["aud10"]["unverified"]["note"] = "This demonstrates production readiness."
        evidence.validate(edited)
