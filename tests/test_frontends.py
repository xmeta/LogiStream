from hashlib import sha256
import json
from pathlib import Path
import unittest
from unittest.mock import patch

from logistream.core.frontends import propose
from reproduction.input_panel import panel
from reproduction.input_study import evaluate, summary, PERSONS


class InputStudy(unittest.TestCase):
    def test_archive_and_live_results(self):
        root = Path(__file__).resolve().parents[1]
        archive = json.loads((root / "results/input-formats.json").read_bytes())
        digest = sha256((root / "reproduction/input_panel.py").read_bytes()).hexdigest()
        self.assertEqual(digest, archive["panel"])
        self.assertEqual(summary(archive["rows"]), archive["summary"])
        for (kind, text, expected), row in zip(panel(), archive["rows"], strict=True):
            if expected is None:
                with self.assertRaises(ValueError):
                    propose(kind, text.encode(), PERSONS)
                self.assertIsNone(row["actual"])
            else:
                actual = propose(kind, text.encode(), PERSONS)
                self.assertEqual(actual, expected)
                self.assertEqual(list(actual), row["actual"])
                self.assertEqual(evaluate(actual, expected), row["answers"])
        for cell in archive["summary"].values():
            self.assertEqual((cell["exact_ir"], cell["correct"], cell["queries_correct"]), (64, 76, 192))
            self.assertEqual((cell["abstain"], cell["wrong_accept"]), (12, 0))

    def test_limits_and_format_isolation(self):
        raw = b'{"prami":["alis","bob"]}'
        self.assertEqual(propose("json", raw.ljust(256), PERSONS), ("prami", "alis", "bob"))
        for kind, text in (("json", raw.ljust(257)), ("json", b"\xff"),
                           ("json", b'{"prami":["alis",["bob"]]}'), ("json", raw.decode()),
                           ("unknown", raw), ("lojban", raw), ("english", raw), ("datalog", raw)):
            with self.assertRaises(ValueError):
                propose(kind, text, PERSONS)

    def test_negative_english_row_cannot_carry_proof_statuses(self):
        negative = "Alis does not love Bob."
        inputs = list(panel())
        rows = [
            dict(kind=kind, raw=text, expected=list(expected) if expected else None,
                 ns=[0] * 10, actual=None, answers=[])
            for kind, text, expected in inputs
        ]
        target = next(row for row in rows if row["kind"] == "english" and row["raw"] == negative)
        with self.assertRaises(ValueError):
            propose("english", negative.encode(), PERSONS)
        clean = summary(rows)["english"]
        self.assertEqual((clean["correct"], clean["wrong_accept"]), (12, 0))

        target["answers"] = ["VERIFIED", "NONDERIVED", "NONDERIVED"]
        with self.assertRaisesRegex(ValueError, "unexpected proof statuses"):
            summary(rows)
        target["actual"] = ["prami", "alis", "bob"]
        incorrect = summary(rows)["english"]
        self.assertEqual((incorrect["correct"], incorrect["wrong_accept"]), (11, 1))
        self.assertEqual(target["answers"], ["VERIFIED", "NONDERIVED", "NONDERIVED"])

    def test_evaluated_row_requires_known_proof_statuses(self):
        rows = [
            dict(kind=kind, raw=text, expected=list(expected) if expected else None,
                 ns=[0] * 10, actual=None, answers=[])
            for kind, text, expected in panel()
        ]
        target = next(row for row in rows if row["kind"] == "english" and
                      row["expected"] and row["expected"][1] != row["expected"][2])
        expected = tuple(target["expected"])
        actual = propose("english", target["raw"].encode(), PERSONS)
        target.update(actual=list(actual), answers=evaluate(actual, expected))
        self.assertEqual(target["answers"], ["VERIFIED", "NONDERIVED", "NONDERIVED"])
        clean = summary(rows)["english"]
        self.assertEqual((clean["total"], clean["supported"], clean["correct"],
                          clean["queries_correct"]), (76, 64, 13, 3))

        target["answers"][0] = "UNKNOWN"
        pending = summary(rows)["english"]
        self.assertEqual(pending, dict(clean, correct=12, queries_correct=2))

        target["answers"][0] = "VALUE"
        with self.assertRaisesRegex(ValueError, "^invalid proof status for evaluated input$"):
            summary(rows)

    def test_reversal_and_checker_failure(self):
        a = ("prami", "alis", "bob")
        b = ("prami", "bob", "alis")
        self.assertEqual(evaluate(b, a), ["NONDERIVED", "VERIFIED", "NONDERIVED"])
        with patch("reproduction.input_study.verify", return_value=False):
            self.assertEqual(evaluate(a, a)[0], "UNKNOWN")
