"""File-boundary comparison using only synthetic result JSON."""
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from reproduction.verify_reproduction import SAVED, verify


class ResultJSONTests(unittest.TestCase):
    def test_unique_fields_on_both_sides(self):
        job = SimpleNamespace(baseline="fixture-baseline.json", output="fixture-output.json")
        folder = Path("synthetic-results")
        saved = b'{"metrics":{"count":4,"ratio":1.0},"environment":{"device":"a"}}'
        actual = b'{"metrics":{"count":4,"ratio":1.0000000001},"environment":{"device":"b"}}'
        duplicate = b'{"metrics":{"count":3,"count":4,"ratio":1.0},"environment":{"device":"a"}}'
        cases = (
            (saved, actual, None),
            (duplicate, actual, "saved result"),
            (saved, duplicate, "reproduced result"),
        )
        for before, after, label in cases:
            files = {SAVED / job.baseline: before, folder / job.output: after}
            with self.subTest(label=label), patch.object(Path, "read_bytes", autospec=True,
                    side_effect=files.__getitem__), redirect_stdout(StringIO()) as output:
                if label is None:
                    verify(job, folder)
                    self.assertEqual(output.getvalue(),
                                     "PASS fixture-baseline.json: 2 scalar fields (environment excluded)\n")
                else:
                    with self.assertRaises(ValueError) as caught:
                        verify(job, folder)
                    self.assertEqual(str(caught.exception), f"{label}: duplicate JSON field")
                    self.assertEqual(output.getvalue(), "")
