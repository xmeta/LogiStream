"""S3 (#127) implementation checks on train/dev only. The test cells are not scored here."""
import ast
from pathlib import Path
import unittest

from logistream.experiments.s3_context import base_snapshot, check_scope, parse, run, space, train_ranker
from reproduction.s3_context import invalid_reasons, primary_difference, run_cell, run_scope
from reproduction.s3_context_panel import CELLS, GROUPS, PERSONS, panel

ROOT = Path(__file__).resolve().parents[1]


class S3Protocol(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.ranker = train_ranker(panel("train", "id"))

    def test_generator_does_not_use_the_checker(self):
        tree = ast.parse((ROOT / "reproduction/s3_context_panel.py").read_text())
        mods = {n.module for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)}
        mods |= {a.name for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names}
        self.assertEqual(mods, {"itertools", "random"})

    def test_person_groups_are_disjoint_and_deterministic(self):
        groups = [set(g) for g in GROUPS.values()]
        self.assertEqual(sum(map(len, groups)), len(PERSONS))
        self.assertEqual(set().union(*groups), set(PERSONS))
        self.assertEqual(panel("dev", "id")[:5], panel("dev", "id")[:5])
        for it in panel("dev", "id"):
            names = {w for w in it["text"].split(" ") if w.startswith("u")}
            self.assertLessEqual(names, set(GROUPS["dev"]))
        self.assertEqual(len(CELLS), 10)

    def test_ranker_is_fixed(self):
        self.assertEqual([round(float(w), 3) for w in self.ranker.weights],
                         [0.186, 1.494, 0.4, -0.151, -0.053, -0.206])

    def test_checker_matches_gold_on_dev(self):
        base = base_snapshot(PERSONS)
        for it in panel("dev", "id"):
            _, gaps, _ = parse(it["text"])
            self.assertEqual(len(space(gaps)), it["space"])
            row = run(it, "full", None, base)
            self.assertEqual(row["calls"], it["space"])
            self.assertTrue(row["outcome"].startswith("faithful_"), row)
        self.assertTrue(all(r["match"] for r in run_scope("dev")))

    def test_dev_id_has_no_invalid_reason_and_strict_collapses_ambiguity(self):
        rows = run_cell("dev", "id", self.ranker)
        self.assertEqual(invalid_reasons(rows, []), [])
        strict = [r for r in rows if r["method"] == "strict"]
        self.assertEqual(sum(r["outcome"] == "unfaithful_accept" for r in strict), 21)
        for r in rows:
            if r["budget"] is not None and r["method"] in ("rule", "learned"):
                self.assertLessEqual(r["calls"], r["budget"])

    def test_pair_cell_minimal_pairs(self):
        rows = run_cell("dev", "pair", self.ranker)
        self.assertEqual(invalid_reasons(rows, []), [])
        its = panel("dev", "pair")
        self.assertEqual(len(its), 60)
        for k in range(0, 60, 4):
            group = its[k:k + 4]
            self.assertEqual(len({it["text"].split(" 。 ")[-1] for it in group}), 1)  # same final sentence
            self.assertEqual([len(it["gold"]) for it in group], [1, 1, 0, 2])
        strict = [r for r in rows if r["method"] == "strict" and r["outcome"] == "unfaithful_accept"]
        self.assertEqual(len(strict), 15)
        self.assertEqual({its[r["item"]]["variant"] for r in strict}, {"two_antecedents"})

    def test_early_stop_is_partial_and_last_element_is_full(self):
        base = base_snapshot(PERSONS)
        pair = panel("dev", "pair")
        two = next(it for it in pair if it["variant"] == "two_antecedents")
        row = run(two, "rule", None, base, self.ranker)  # 2nd survivor is the last reading
        self.assertEqual((row["verdict"], row["outcome"]), ("AMBIGUOUS", "faithful_ambiguous"))
        load = panel("dev", "load")
        rows = [run(it, "rule", None, base, self.ranker) for it in load[:20]]
        partial = [r for r in rows if r["outcome"] == "ambiguous_partial"]
        self.assertTrue(partial)
        self.assertTrue(all(r["verdict"] == "AMBIGUOUS" and r["calls"] < r["space"] for r in partial))

    def test_primary_difference_needs_complete_pairs(self):
        with self.assertRaises(ValueError):
            primary_difference([])

    def test_scope_checker_rejects_other_forms(self):
        it = dict(panel("dev", "scope")[0])
        it["text"] = it["text"].replace("全員", "誰か")
        with self.assertRaises(ValueError):
            check_scope(it)
        with self.assertRaises(ValueError):
            parse("u1 は u2 を 愛していない 。")


class S3BudgetBoundary(unittest.TestCase):
    def test_first_survivor_is_not_unique_before_remaining_candidate(self):
        item = next(it for it in panel("dev", "pair") if it["variant"] == "two_antecedents")
        base = base_snapshot(PERSONS)
        # The deliberately non-exhaustive control proves that the first choice passes.
        first = run(item, "strict", 1, base)
        self.assertEqual((first["space"], first["calls"], first["status"]), (2, 1, "UNIQUE"))

        limited = run(item, "rule", 1, base)
        self.assertEqual((limited["calls"], limited["status"], limited["outcome"],
                          limited["verdict"], limited["resolved"]),
                         (1, "BUDGET", "budget_abstain", None, False))

        complete = run(item, "rule", 2, base)
        self.assertEqual((complete["calls"], complete["verdict"], complete["outcome"]),
                         (2, "AMBIGUOUS", "faithful_ambiguous"))


if __name__ == "__main__":
    unittest.main()
