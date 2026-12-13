"""Implementation checks for the preregistered #77 evaluation (dev split only)."""
import ast
import subprocess
from dataclasses import replace
from tempfile import TemporaryDirectory
from unittest.mock import patch
from pathlib import Path
import unittest

from reproduction import faithfulness_eval as evaluation
from reproduction.faithfulness_eval import report, voice_blind
from reproduction.faithfulness_panel import QUESTIONS, SPLITS, TEMPLATES, panel

ROOT = Path(__file__).resolve().parents[1]


class FaithfulnessEvalProtocol(unittest.TestCase):
    def test_gold_is_independent_of_the_system(self):
        tree = ast.parse((ROOT / "reproduction/faithfulness_panel.py").read_text(encoding="utf-8"))
        imported = {a.name for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names}
        imported |= {n.module for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)}
        self.assertEqual(imported, {"itertools"})

    def test_panel_shape_and_split_isolation(self):
        self.assertFalse(set(SPLITS["dev"]) & set(SPLITS["test"]))
        self.assertEqual(QUESTIONS, ("forward", "reverse"))
        self.assertEqual(len(TEMPLATES), 20)
        for split, expected in (("dev", 240), ("test", 480)):
            names = SPLITS[split]
            n = len(set(names))
            self.assertEqual(len(names), n)
            self.assertEqual(n * (n - 1) * len(TEMPLATES) * len(QUESTIONS), expected)
        rows = list(panel("dev"))
        self.assertEqual(len(rows), 240)
        self.assertEqual(rows, list(panel("dev")))
        self.assertEqual({w for r in rows for w in r["query"][1:]}, set(SPLITS["dev"]))
        self.assertEqual(sum(1 for t in TEMPLATES if t[4] is None), 10)

    def test_c3_checks_the_supported_verdict_directly(self):
        real = evaluation.decide
        supported, refuted = [], []

        def observe(base, sem, formals, truth=None):
            v = real(base, sem, formals, truth)
            if truth:
                (refuted if evaluation.REFUTED in truth.values() else supported).append(v)
            return v

        with patch.object(evaluation, "decide", observe):
            rows = report("dev")["premise_rows"]
        self.assertEqual(len(rows), 36)
        for ok, changed, row in zip(supported, refuted, rows, strict=True):
            self.assertEqual(ok.status, "ACCEPT")
            self.assertTrue(ok.grounded)
            self.assertFalse(changed.grounded)
            self.assertTrue(row["same_proof_status"])
            self.assertEqual(ok.premise_truth, tuple((p, "SUPPORTED") for p in sorted(ok.assumptions)))
            self.assertEqual(changed.premise_truth, tuple((p, "REFUTED") for p in sorted(ok.assumptions)))
            self.assertEqual(replace(changed, premise_truth=ok.premise_truth), ok)

        # A difference confined to the SUPPORTED baseline must be observable.
        def changed_baseline(base, sem, formals, truth=None):
            v = real(base, sem, formals, truth)
            if truth and set(truth.values()) == {"SUPPORTED"}:
                return replace(v, base_identity="different")
            return v

        with patch.object(evaluation, "decide", changed_baseline):
            r = report("dev")
        self.assertFalse(r["criteria"]["C3_refuted_premise_not_grounded"])
        self.assertTrue(all(not row["same_proof_status"] for row in r["premise_rows"]))

    def test_local_reservation_preconditions(self):
        with TemporaryDirectory() as tmp, patch.object(evaluation, "ROOT", Path(tmp)), \
                patch.object(Path, "cwd", return_value=Path(tmp)), \
                patch.object(evaluation.subprocess, "run") as git:
            output = Path(tmp) / evaluation.OFFICIAL
            output.parent.mkdir()
            for tip, status in [("other", ""), ("abc", " M changed"), ("abc", "")]:
                git.side_effect = [subprocess.CompletedProcess([], 0, stdout=s)
                                   for s in ("", "abc", tip, status)]
                if tip != "abc" or status:
                    with self.assertRaises(SystemExit):
                        evaluation._reserve(evaluation.OFFICIAL)
                    self.assertFalse(output.exists())
                else:
                    commit, stream = evaluation._reserve(evaluation.OFFICIAL)
                    with stream:
                        self.assertEqual(commit, "abc")
                        self.assertTrue(output.is_file())
                    self.assertEqual(output.read_bytes(), b"")

    def test_reservation_is_exclusive_before_scoring(self):
        # A scratch path and mocked Git only. No call to main or to the test split.
        with TemporaryDirectory() as tmp, patch.object(evaluation, "ROOT", Path(tmp)), \
                patch.object(Path, "cwd", return_value=Path(tmp)), \
                patch.object(evaluation.subprocess, "run") as git:
            output = Path(tmp) / evaluation.OFFICIAL
            output.parent.mkdir()
            with self.assertRaises(SystemExit):
                evaluation._reserve("other.json")
            git.assert_not_called()
            git.return_value.stdout = ""
            with self.assertRaises(SystemExit):
                evaluation._reserve(evaluation.OFFICIAL)
            self.assertFalse(output.exists())

            def clean(args, **kwargs):
                self.assertTrue(kwargs["check"])
                if args[1] == "status":
                    output.touch(exist_ok=False)  # another worker reserved it first
                return subprocess.CompletedProcess(args, 0, stdout="abc" if args[1] == "rev-parse" else "")

            git.side_effect = clean
            with self.assertRaises(SystemExit):
                evaluation._reserve(evaluation.OFFICIAL)
            self.assertEqual(output.read_bytes(), b"")
            git.reset_mock()
            with self.assertRaises(SystemExit):
                evaluation._reserve(evaluation.OFFICIAL)
            git.assert_not_called()

    def test_voice_blind_control_reverses_roles(self):
        self.assertEqual(voice_blind("Ben is loved by Ana."), "Ben loves Ana.")
        self.assertEqual(voice_blind("la .ben. se prami la .ana."), "la .ben. prami la .ana.")
        self.assertEqual(voice_blind("Ana loves Ben."), "Ana loves Ben.")

    def test_dev_report(self):
        r = report("dev")
        self.assertEqual(r["status"], "SUPPORTED")
        self.assertTrue(r["annotation_sanity"])
        self.assertEqual(r["positive_control_detected"], 12)
        self.assertEqual((r["injections"], r["refuted_premise_checks"]), (216, 36))
        self.assertEqual({j["status_in"] for j in r["injection_rows"]}, {"VERIFIED"})
        wrong = [x for x in r["rows"] if x["system"] == "voice_blind" and x["outcome"] == "unfaithful_accept"]
        self.assertEqual({(x["template"], x["question"]) for x in wrong}, {("P2", "reverse"), ("P4", "reverse")})
        fe = r["systems"]["frontend"]["all"]
        self.assertEqual(fe["n"], 240)
        self.assertEqual({k: v for k, v in fe["counts"].items() if v},
                         {"faithful_accept": 36, "faithful_nonderived": 36,
                          "faithful_abstain": 120, "unfaithful_abstain": 48})
        self.assertEqual(r["systems"]["frontend"]["cells"]["japanese"]["coverage"][:2], [0, 24])


if __name__ == "__main__":
    unittest.main()
