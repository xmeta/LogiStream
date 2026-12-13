from dataclasses import replace
import unittest
import json
from pathlib import Path

from reproduction.binding_analysis import decision
from reproduction.binding_repair import canonical, orders, swap

from logistream.experiments.binding import Receipt, answer, check, parse
from reproduction.binding_panel import panel, pairs
from reproduction.binding_trial import ledger


class BindingTests(unittest.TestCase):
    def test_frozen_interval(self):
        data = json.loads((Path(__file__).resolve().parents[1] / "results/binding-v1.json").read_bytes())
        result = decision(data["rows"])
        self.assertEqual(result["status"], data["status"])
        self.assertAlmostEqual(result["delta"], data["delta"])
        for a, b in zip(result["interval"], data["interval"], strict=True):
            self.assertAlmostEqual(a, b)
        with self.assertRaises(ValueError):
            decision(data["rows"][:-1])

    def test_whole_argument_swap(self):
        order = orders(panel("train"))
        for _, _, text, label in panel("dev"):
            fixed = canonical(text, order)
            self.assertEqual(fixed, canonical(swap(text), order))
            self.assertEqual(parse(fixed), label)
        self.assertEqual(canonical("u7 に u9 が 支援された", {}), "u7 に u9 が 支援された")

    def test_development_examples(self):
        self.assertFalse(set(pairs("dev")) & set(pairs("train")))
        for _, _, text, gold in panel("dev"):
            self.assertEqual(parse(text), gold)
        for text in ("u0 が u1 に 支援した", "u01 が u2 を 支援した",
                     "u32 が u1 を 支援した", "u1 が u1 を 支援した"):
            self.assertIsNone(parse(text))

    def test_independent_minimal_pairs(self):
        for text in ("u3 が u9 を 支援した", "u9 を u3 が 支援した",
                     "u9 が u3 に 支援された", "u3 に u9 が 支援された"):
            self.assertEqual(parse(text), (3, 9, 0))
        self.assertEqual(parse("u9 が u3 を 支援しなかった"), (9, 3, 1))
        self.assertEqual(parse("u9 に u3 が 支援されなかった"), (9, 3, 1))

    def test_both_directions_and_polarities_have_sources(self):
        live = ledger("dev")
        _, _, text, fact = next(panel("dev"))
        x, y, p = fact
        _, receipt = answer(live, 1, text, "rule", [])
        self.assertTrue(check(live, 1, text, receipt))
        for changed in ((y, x, p), (x, y, 1 - p)):
            self.assertFalse(check(live, 1, text, Receipt(text, 1, changed, live[changed])))
        for other in (replace(receipt, source=True), replace(receipt, version=True),
                      replace(receipt, text=text + " "), replace(receipt, fact=(x, y, False))):
            self.assertFalse(check(live, 1, text, other))
        self.assertFalse(check(live, 2, text, receipt))
        del live[fact]
        self.assertFalse(check(live, 2, text, replace(receipt, version=2)))
        self.assertIsNone(answer(live, 2, text, "rule", [])[1])
