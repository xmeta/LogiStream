"""#69 step 3b: the coverage and power simulation, on small synthetic populations."""
import unittest

import numpy as np

from reproduction import neural_crossover_coverage as C
from reproduction import neural_crossover_decide as D


def population(m=40, seed=0, decided_g=None):
    rng = np.random.default_rng(seed)
    g, c = "N-guided", "S-demand"
    return {"condition": "C00", "method": g, "against": c,
            g: {"times": list(rng.lognormal(15, 0.3, m)), "fixed_ns": 1e9,
                "decided": decided_g or [True] * m},
            c: {"times": list(rng.lognormal(12, 0.6, m)), "fixed_ns": 1e7, "decided": [True] * m}}


class Ratio(unittest.TestCase):
    def test_the_true_ratio_scales_with_the_guided_method(self):
        p = population()
        r = C.true_ratio(p)
        self.assertAlmostEqual(C.true_ratio(p, scale=0.5), r / 2)
        out = C.simulate(p, 0.8, 0.05, 500, 3, np.random.default_rng(1), n=60)
        self.assertAlmostEqual(out["true"], 0.8)
        self.assertEqual(out["sims"], 3)

    def test_far_from_the_threshold_the_verdict_side_is_always_reached(self):
        p = population()
        rng = np.random.default_rng(2)
        low = C.simulate(p, 0.3, 0.05, 500, 20, rng, n=200)
        high = C.simulate(p, 3.0, 0.05, 500, 20, rng, n=200)
        self.assertEqual((low["below_superior"], low["above_inferior"]), (20, 0))
        self.assertEqual((high["below_superior"], high["above_inferior"]), (0, 20))

    def test_draws_with_no_decision_are_counted(self):
        p = C.few_decided(population(m=40), 0.025)  # one decided query in the population
        self.assertEqual(sum(p["N-guided"]["decided"]), 1)
        out = C.simulate(p, 1.0, 0.05, 500, 3, np.random.default_rng(3), n=20)
        self.assertGreater(out["infinite_draws"], 0)


class Difference(unittest.TestCase):
    def test_no_discordant_query_is_always_covered(self):
        # at the test's 810 queries the interval of 0 - 0 clears -1 point; at 100 it cannot
        for n, keeps in ((C.N, 50), (100, 0)):
            out = C.difference((0.0, 0.0), D.ALPHA, 50, np.random.default_rng(4), n=n)
            self.assertEqual((out["low_miss"], out["high_miss"]), (0, 0))
            self.assertEqual(out["lower_at_least_minus_margin"], keeps)


class Verdict(unittest.TestCase):
    def test_a_miss_rate_well_above_nominal_is_a_shortfall(self):
        ok = {"level": "check", "population": "x", "target": 1.0, "sims": 1000,
              "nominal_per_side": 0.025, "low_miss": 25, "high_miss": 20}
        bad = {**ok, "low_miss": 60}
        self.assertEqual(C.verdict({"ratio": [ok], "difference": []})["result"], "covered")
        out = C.verdict({"ratio": [bad], "difference": []})
        self.assertEqual(out["result"], "shortfall")
        self.assertEqual(out["shortfalls"][0]["side"], "low_miss")


if __name__ == "__main__":
    unittest.main()
