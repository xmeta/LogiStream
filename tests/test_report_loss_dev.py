"""Explicit paid-report worlds and integer response-table losses."""
from fractions import Fraction as F
from itertools import product
import unittest

from reproduction.observation_value_dev import compare as original
from reproduction.report_loss_dev import compare


def enumerate_channel(n, channel, selective):
    groups = {False: [], True: []}
    missing = 0
    for x, y, z in product(range(20), range(20), range(2)):
        truth = x < n
        if channel == "none":
            signal = False
        elif channel == "A":
            signal = y < 16 if truth else y >= 17
        else:
            signal = y < 19 if truth else y >= 19
        if selective and signal and (channel == "B" or z == 0):
            missing += 1
        else:
            groups[signal].append(truth)
    squared = F()
    for group in groups.values():
        if group:
            forecast = F(sum(group), len(group))
            squared += sum((truth-forecast)**2 for truth in group)
    price = {"none": 0, "A": 1, "B": 3}[channel]
    best = None
    for table in product((None, False, True), repeat=2):
        hold = wrong = 0
        for signal, group in groups.items():
            if table[signal] is None:
                hold += len(group)
            else:
                wrong += sum(t != table[signal] for t in group)
        total = 6*(missing+hold) + 20*wrong + 800*price
        if best is None or total < best[0]:
            best = total, missing, hold, wrong, squared, price
    return best


class ReportLossTests(unittest.TestCase):
    def test_all_rows(self):
        for n, model in product((4, 10, 16), ("complete", "selective")):
            pool = [enumerate_channel(n, c, model == "selective") for c in ("none", "A", "B")]
            for budget, size in ((0, 1), (1, 2), (3, 3)):
                allowed = pool[:size]
                paid = allowed[1:] or allowed
                random = tuple(sum(column)/F(len(paid)) for column in zip(*paid))
                ref = [allowed[0], paid[0], random, min(allowed, key=lambda row: row[0])]
                actual = compare(n, budget, model)
                for name, row in zip(("none", "fixed", "random", "value"), ref, strict=True):
                    r = actual[name]
                    self.assertEqual((800*r.loss, r.missing, r.hold, r.wrong, r.squared, r.price), row)
                    self.assertLessEqual(r.price, budget)
                    m = r.metrics()
                    self.assertEqual(m["missing"]+m["held_with_score"]+m["decision"], 1)
                    if model == "complete":
                        old = original(n, budget)[name]
                        self.assertEqual((r.loss, m["error"], m["held_with_score"], r.price),
                                         (old.total, old.error, old.abstain, old.cost))

    def test_denominators(self):
        r = compare(10, 3, "selective")
        self.assertIsNone(r["none"].metrics()["decision_error"])
        self.assertEqual(r["none"].metrics()["brier"], F(1, 4))
        self.assertEqual(r["random"].metrics()["decision_error"], F(r["random"].wrong, 505))
        self.assertIsNone(compare(10, 3, "unknown"))
        self.assertIsNone(compare(10, True, "complete"))

    def test_refund_counterfactual(self):
        # Even if an unavailable report were refunded, the winner stays the same here.
        for n in (4, 10, 16):
            pool = [enumerate_channel(n, c, True) for c in ("none", "A", "B")]
            for size in (1, 2, 3):
                self.assertEqual(min(pool[:size], key=lambda row: row[0]),
                                 min(pool[:size], key=lambda row: row[0] - row[1]*row[-1]))
