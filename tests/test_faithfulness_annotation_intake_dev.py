import json
import subprocess
import sys
import unittest

from reproduction.faithfulness_annotation_intake_dev import EXPECTED_IDS, shape_error


def fake_rows():
    return [
        {"id": EXPECTED_IDS[0], "readings": ["synthetic-placeholder"]},
        {"id": EXPECTED_IDS[1], "readings": []},
        {"id": EXPECTED_IDS[2], "readings": ["synthetic-placeholder"]},
    ]


class SubmissionShapeTests(unittest.TestCase):
    def test_complete_submission_accepts_explicit_empty_readings(self):
        rows = fake_rows()
        self.assertIsNone(shape_error(EXPECTED_IDS, rows))
        self.assertIsNone(shape_error(EXPECTED_IDS, rows[::-1]))

    def test_omitted_id_rejected(self):
        self.assertEqual(shape_error(EXPECTED_IDS, fake_rows()[:-1]), "missing-id")

    def test_duplicate_replacement_rejected_even_with_expected_length(self):
        one, two, _ = fake_rows()
        duplicate = [one, two, two]
        self.assertEqual(len(duplicate), len(EXPECTED_IDS))
        self.assertEqual(shape_error(EXPECTED_IDS, duplicate), "duplicate-id")

    def test_missing_readings_differs_from_explicit_empty_list(self):
        rows = fake_rows()
        del rows[1]["readings"]
        self.assertEqual(shape_error(EXPECTED_IDS, rows), "missing-readings")

    def test_null_readings_not_interpreted_as_an_empty_list(self):
        rows = fake_rows()
        rows[1]["readings"] = None
        self.assertEqual(shape_error(EXPECTED_IDS, rows), "invalid-readings")

    def test_unexpected_id_rejected(self):
        rows = fake_rows()
        rows[1]["id"] += "-unexpected"
        self.assertEqual(shape_error(EXPECTED_IDS, rows), "unexpected-id")

    def test_duplicate_expected_id_rejected_before_validation(self):
        expected = (EXPECTED_IDS[0], EXPECTED_IDS[1], EXPECTED_IDS[1])
        self.assertEqual(shape_error(expected, fake_rows()), "duplicate-expected-id")

    def test_noncontract_metadata_rejected(self):
        rows = fake_rows()
        rows[1]["extra"] = "synthetic-placeholder"
        self.assertEqual(shape_error(EXPECTED_IDS, rows), "unexpected-row-field")

    def test_standalone_cli_runs_only_the_built_in_checks(self):
        command = [sys.executable, "-B", "-m", "reproduction.faithfulness_annotation_intake_dev"]
        result = subprocess.run(command, capture_output=True, text=True, check=True)
        self.assertEqual(json.loads(result.stdout), {
            "synthetic_only": True,
            "checks": {
                "complete": None,
                "missing_id": "missing-id",
                "duplicate_replacement": "duplicate-id",
                "missing_readings": "missing-readings",
            },
            "passed": True,
        })
        with_argument = subprocess.run(command + ["synthetic-filename.json"], capture_output=True)
        self.assertEqual(with_argument.returncode, 2)
        self.assertEqual(with_argument.stdout, b"")


if __name__ == "__main__":
    unittest.main()
