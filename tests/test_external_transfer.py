from pathlib import Path
import json
import unittest
from unittest.mock import patch

from logistream.experiments.branch_transfer import compile_branches
from logistream.experiments.unary_transfer import Unsupported, prove
from reproduction import branch_transfer, external_transfer


class Transfer(unittest.TestCase):
    def test_archive(self):
        root = Path(__file__).resolve().parents[1] / "results"
        first, second = [json.loads((root / f"transfer-v{i}.json").read_bytes()) for i in (1, 2)]
        for run in (first, second):
            self.assertEqual(run["digest"], external_transfer.DIGEST)
            self.assertEqual(len(run["rows"]), 600)
        results = external_transfer.summary(first["rows"])
        self.assertEqual(sum(g.get("verified", 0) for g in results.values()), 315)
        self.assertEqual(sum(g.get("demand_nodes", 0) for g in results.values()), 1184)
        self.assertEqual(sum(g.get("scan_nodes", 0) for g in results.values()), 4763)
        self.assertEqual(branch_transfer.summarize(second["rows"]), dict(
            total=600, base=32, expanded=497, overlap=0, lost=0, unconfirmed=0, unscorable=69))
        with self.assertRaises(ValueError):
            branch_transfer.summarize(second["rows"][:-1])
        scored = next(r for r in second["rows"] if r["expanded"]["reason"] is None)
        scored["expanded"]["scan"]["stale"] = 1
        with self.assertRaises(ValueError):
            branch_transfer.summarize(second["rows"])

    def test_each_branch_needs_a_proof(self):
        question = "Each robin is red. Ida is a robin or a finch."
        goal = "Prove: Ida is red."
        partial = branch_transfer.evaluate(question, goal, True)
        self.assertEqual(partial["branches"], 2)
        self.assertEqual(partial["scan"]["verified"], 1)
        self.assertFalse(branch_transfer.accepted(partial))
        with patch("reproduction.branch_transfer.prove", side_effect=[
                ("VERIFIED", ((1,),)), ("NONDERIVED", ()),
                ("NONDERIVED", ()), ("NONDERIVED", ()),
                ("NONDERIVED", ())]), patch("reproduction.branch_transfer.verify", return_value=False):
            with self.assertRaisesRegex(ValueError, "branch status disagreement"):
                branch_transfer.evaluate(question, goal, True)
        full = branch_transfer.evaluate("Every finch is red. " + question, goal, True)
        self.assertTrue(branch_transfer.accepted(full))
        self.assertEqual(full["demand"]["stale"], 0)
        with patch("logistream.experiments.unary_transfer.verify", return_value=False):
            self.assertFalse(branch_transfer.accepted(
                branch_transfer.evaluate("Every finch is red. " + question, goal, True)))

    def test_no_negation_by_absence(self):
        for mode in ("scan", "demand"):
            for prop, expected in (("red", "NONDERIVED"), ("not red", "VERIFIED")):
                branches, goals = compile_branches(
                    f"Everything that is not red and small is cold. Ida is {prop}. Ida is small.",
                    "Prove: Ida is cold.")
                self.assertEqual(prove(branches[0], goals, mode)[0], expected)
            branches, goals = compile_branches("Ida is red. Ida is not red.", "Prove: Ida is warm.")
            self.assertEqual(prove(branches[0], goals, mode)[0], "NONDERIVED")

    def test_bounds_and_refusals(self):
        goal = "Prove: Ida is blue."
        for question in ("Ida is red and green or blue.", "Each robin is red or green.",
                         "Ida is red. Eva is blue.", "Ida is blue. " * 64 + "Ida is red.",
                         "Ida is red or blue. " * 4 + "Ida is blue or green.",
                         "Ida is " + "x" * 8192 + "."):
            with self.assertRaises(Unsupported):
                compile_branches(question, goal)
        branches, _ = compile_branches(" ".join(["Ida is blue or green."] * 4), goal)
        self.assertEqual(len(branches), 16)
