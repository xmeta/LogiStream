"""#69: the decision-rate interval and the dev power estimate."""
import json
import math
import tempfile
import unittest
from pathlib import Path

from reproduction import neural_crossover_power as P


class Bounds(unittest.TestCase):
    def test_clopper_pearson_matches_known_values(self):
        # 95% two-sided for 3/50: [0.01254, 0.16548]
        self.assertAlmostEqual(P.lower(3, 50, 0.025), 0.012548, places=5)
        self.assertAlmostEqual(P.upper(3, 50, 0.025), 0.165482, places=5)
        self.assertEqual((P.lower(0, 10, 0.05), P.upper(10, 10, 0.05)), (0.0, 1.0))
        with self.assertRaises(ValueError):
            P.upper(3, 2, 0.05)

    def test_protocol_example(self):
        """The protocol's text: n = 200 and no discordant pairs gives about -4.0 points, and
        about 800 problems are needed for -1 point."""
        lo, hi = P.bounds(0, 0, 200)
        self.assertAlmostEqual(100 * lo, -3.955, places=2)
        self.assertAlmostEqual(lo, -hi)
        n = P.needed(0, 0)
        self.assertTrue(800 <= n <= 810, n)
        self.assertGreaterEqual(P.bounds(0, 0, n)[0], -P.MARGIN)
        self.assertLess(P.bounds(0, 0, n - 1)[0], -P.MARGIN)

    def test_needed_grows_with_losses_and_gives_up_past_the_margin(self):
        self.assertLess(P.needed(0.01, 0), P.needed(0, 0))
        self.assertGreater(P.needed(0, 0.005), P.needed(0, 0))
        self.assertIsNone(P.needed(0, 0.02))


class Estimate(unittest.TestCase):
    def runs(self, statuses):
        """One condition; ``statuses[method]`` lists per round the status of queries 0, 1, ..."""
        runs = []
        for method, rounds in statuses.items():
            for r, row in enumerate(rounds):
                runs.append({"method": method, "round": r, "prepare_ns": 1000 * r, "rows": [
                    {"kind": "query", "index": i, "status": s, "ns": 10 ** 6 * (i + 1)}
                    for i, s in enumerate(row)]})
        return {"condition": "C00", "runs": runs}

    def test_majority_and_pairs(self):
        d, u = "VERIFIED", "UNKNOWN"
        statuses = {m: [[d, d, d]] * 5 for m in ("S-demand", "S-cut", "H-order", "H-slice", "S-rust")}
        # query 2 decided in only 2 of 5 rounds: not decided; query 1 in 3 of 5: decided
        statuses["N-guided"] = [[d, d, u], [d, d, u], [d, d, d], [d, u, d], [d, u, u]]
        statuses["N-slice"] = [[d, d, d]] * 5
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "runs.jsonl"
            path.write_text(json.dumps(self.runs(statuses)) + "\n", encoding="utf-8")
            table = P.decisions(path)
        self.assertEqual(table["C00"]["N-guided"], {0: True, 1: True, 2: False})
        rows = {(r["role"], r["method"], r["against"]): r for r in P.estimate(table)}
        self.assertEqual(len(rows), len(P.PAIRS))
        r = rows[("H1", "N-guided", "S-demand")]
        self.assertEqual((r["n"], r["b"], r["c"]), (3, 0, 1))
        self.assertFalse(r["non_inferior"])
        self.assertTrue(math.isclose(r["lower"], P.bounds(0, 1, 3)[0]))
        self.assertEqual(rows[("H1b", "N-slice", "H-slice")]["c"], 0)
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "runs.jsonl"
            path.write_text(json.dumps(self.runs(statuses)) + "\n", encoding="utf-8")
            t = P.times(path)["C00"]
        # median preparation 2000 ns plus 1 + 2 + 3 ms, over the decided queries
        self.assertEqual(t["N-guided"]["decided"], 2)
        self.assertAlmostEqual(t["N-guided"]["ms_per_decided"], (2000 + 6e6) / 2 / 1e6)
        self.assertAlmostEqual(t["S-demand"]["ms_per_decided"], (2000 + 6e6) / 3 / 1e6)


if __name__ == "__main__":
    unittest.main()
