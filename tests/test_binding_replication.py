import unittest

from logistream.experiments.binding import parse
from reproduction.binding_panel import pairs as original_pairs
from reproduction.binding_repair import canonical, orders, swap
from reproduction.binding_replication import run_cell
from reproduction.binding_replication_analysis import _validate, decision
from reproduction.binding_replication_panel import CELLS, SEEDS, pairs, panel


class ReplicationPanelTests(unittest.TestCase):
    def test_fresh_partition_and_sizes(self):
        train, dev, test = (pairs(s) for s in ("train", "dev", "test"))
        self.assertEqual((len(train), len(dev), len(test)), (96, 32, 368))
        self.assertFalse(set(train) & set(dev) or set(train) & set(test) or set(dev) & set(test))
        self.assertNotEqual(train, original_pairs("train"))

    def test_withheld_forms_never_reach_training(self):
        for cell, spec in CELLS.items():
            self.assertFalse(set(spec["train"]) & set(spec["novel"]), cell)
            forms = {form for _, form, _, _ in panel("train", spec["train"])}
            self.assertEqual(forms, set(spec["train"]))

    def test_generator_agrees_with_independent_rule_on_dev(self):
        for _, _, text, label in panel("dev", range(4)):
            self.assertEqual(parse(text), label)

    def test_normalization_scope_per_cell(self):
        # H1/H2 withhold one order of an observed particle pair; N never sees
        # the passive pair, so normalization must leave those sentences alone.
        for cell, mapped in (("H1", True), ("H2", True), ("N", False)):
            order = orders(list(panel("train", CELLS[cell]["train"])))
            for _, _, text, label in panel("dev", CELLS[cell]["novel"]):
                fixed = canonical(text, order)
                self.assertEqual(fixed != text, mapped, cell)
                self.assertEqual(parse(fixed), label)
                if mapped:
                    self.assertEqual(fixed, canonical(swap(text), order))

    def test_dev_pipeline_and_decision(self):
        rows = [r for c in CELLS for r in run_cell(c, "dev")]
        by_key = {(r["cell"], r["method"], r["seed"], r["normalized"], r["novel"]): r
                  for r in rows}
        self.assertEqual(len(by_key), len(rows))
        self.assertEqual(len(rows), len(CELLS) * 3 * len(SEEDS) * 4)
        for r in rows:
            self.assertEqual(r["correct"] + r["wrong"] + r["abstain"], r["n"])
            self.assertEqual((r["wrong"], r["stale"], r["withdrawn"]), (0, 0, 0))
        for s in SEEDS:
            for cell in ("H1", "H2"):
                r = by_key[cell, "position", s, True, True]
                self.assertEqual(r["correct"], r["n"])
                self.assertEqual(r["applied"], r["n"])
            for m in ("direct", "position"):
                self.assertEqual(by_key["N", m, s, True, True]["applied"], 0)
            self.assertEqual(by_key["N", "position", s, True, True]["abstain"], 256)
            self.assertLessEqual(by_key["N", "direct", s, True, True]["correct"], 7)
        result = decision(rows, groups=32)
        self.assertEqual(result["status"], "REPLICATED")
        self.assertTrue(result["scope_control"])
        # The analysis defaults to the 368 sealed test pairs, so dev rows are rejected.
        with self.assertRaises(ValueError):
            decision(rows)
        broken = [dict(r) for r in rows]
        for r in broken:
            if (r["cell"], r["method"], r["normalized"], r["novel"]) == ("H1", "position", True, True):
                counts = list(r["per_form"]["1"])
                counts[0] -= 1
                r.update(per_form={"1": counts}, per_pair=counts, correct=sum(counts),
                         abstain=r["abstain"] + 1)
                break
        with self.assertRaisesRegex(ValueError, "known image"):
            decision(broken, groups=32)

    def test_validation_rejects_missing_rows(self):
        with self.assertRaises(ValueError):
            _validate([], 368)


if __name__ == "__main__":
    unittest.main()
