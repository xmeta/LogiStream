"""Implementation checks for the preregistered #77 evaluation (dev split only)."""
import ast
from pathlib import Path
import unittest

from reproduction.faithfulness_eval import report, voice_blind
from reproduction.faithfulness_panel import SPLITS, TEMPLATES, panel

ROOT = Path(__file__).resolve().parents[1]


class FaithfulnessEvalProtocol(unittest.TestCase):
    def test_gold_is_independent_of_the_system(self):
        tree = ast.parse((ROOT / "reproduction/faithfulness_panel.py").read_text())
        imported = {a.name for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names}
        imported |= {n.module for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)}
        self.assertEqual(imported, {"itertools"})

    def test_panel_shape_and_split_isolation(self):
        self.assertFalse(set(SPLITS["dev"]) & set(SPLITS["test"]))
        for split, pairs in (("dev", 6), ("test", 12)):
            rows = list(panel(split))
            self.assertEqual(len(rows), pairs * len(TEMPLATES) * 2)
            self.assertEqual(rows, list(panel(split)))
            names = {w for r in rows for w in r["query"][1:]}
            self.assertEqual(names, set(SPLITS[split]))
        self.assertEqual(sum(1 for t in TEMPLATES if t[4] is None), 10)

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
