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

    def test_a_sample_with_no_decision_takes_the_decisions_rule_not_an_interval(self):
        m = 40
        cases = {
            # the guided method decides only query 0: most samples of 10 miss it -> inferior
            "guided": (dict(decided_g=[j == 0 for j in range(m)]), None, "inferior"),
            # each decides one other query: samples missing both -> unresolved
            "both": (dict(decided_g=[j == 0 for j in range(m)]), [j == 1 for j in range(m)], "unresolved"),
        }
        for name, (kw, control, rule) in cases.items():
            with self.subTest(name):
                p = population(m=m, **kw)
                if control is not None:
                    p["S-demand"]["decided"] = control
                out = C.simulate(p, 1.0, 0.05, 200, 40, np.random.default_rng(5), n=10)
                self.assertGreater(out["no_interval"], 0)
                self.assertEqual(out["with_interval"] + out["no_interval"], 40)
                self.assertGreaterEqual(out["verdicts"][rule], out["no_interval"] - out["verdicts"]["inferior"]
                                        if rule == "unresolved" else out["no_interval"])
        with self.subTest("control only"):
            # the control decides one query: samples without it still get an interval (ratio 0 draws)
            p = population(m=m)
            p["S-demand"]["decided"] = [j == 0 for j in range(m)]
            out = C.simulate(p, 1.0, 0.05, 200, 40, np.random.default_rng(6), n=10)
            self.assertEqual(out["no_interval"], 0)
            self.assertEqual(sum(out["verdicts"].values()), 40)

    def test_the_spread_counts_fixed_costs_and_decisions(self):
        p = population()
        base = C.spread(p, n=100)
        # a fixed cost is spread over more queries at a larger n, so it damps the spread
        free = population()
        for m in ("N-guided", "S-demand"):
            free[m]["fixed_ns"] = 0
        self.assertAlmostEqual(C.spread(free, n=400) * 2, C.spread(free, n=100))
        self.assertLess(base, C.spread(free, n=100))
        q = population(decided_g=[j % 2 == 0 for j in range(40)])
        self.assertGreater(C.spread(q, n=100), base)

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
    def case(self, **kw):
        return {"level": "check", "population": "x", "target": 1.0, "sims": 1000,
                "with_interval": 1000, "nominal_per_side": 0.025, "low_miss": 0, "high_miss": 0, **kw}

    def test_a_miss_rate_well_above_nominal_is_a_shortfall(self):
        out = C.verdict({"ratio": [self.case(low_miss=60)], "difference": []})
        self.assertEqual((out["result"], out["passes"]), ("shortfall", False))
        self.assertEqual(out["shortfalls"][0]["side"], "low_miss")

    def test_not_refuted_is_not_shown(self):
        # 25 misses in 1000 at a nominal 2.5 %: no shortfall, but no evidence of coverage
        out = C.verdict({"ratio": [self.case(low_miss=25, high_miss=20)], "difference": []})
        self.assertEqual((out["result"], out["passes"]), ("inconclusive", False))
        # 0 in 100 at the protocol's 0.0625 %: the upper bound is 2.95 %, 47 times nominal
        tiny = self.case(sims=100, with_interval=100, nominal_per_side=0.000625)
        self.assertEqual(C.side(0, 100, 0.000625), "inconclusive")
        self.assertFalse(C.verdict({"ratio": [tiny], "difference": []})["passes"])
        self.assertEqual(C.side(0, 0, 0.025), "inconclusive")

    def test_only_shown_coverage_passes(self):
        out = C.verdict({"ratio": [self.case()], "difference": []})
        self.assertEqual((out["result"], out["passes"]), ("supported", True))
        self.assertEqual(out["counts"], {"shortfall": 0, "inconclusive": 0, "supported": 2})


if __name__ == "__main__":
    unittest.main()
