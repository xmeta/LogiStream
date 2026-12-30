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


METHODS = ("S-demand", "S-cut", "S-rust", "H-order", "H-slice", "N-guided", "N-slice")
SETTING = {"schema": 1, "methods": sorted(METHODS), "rounds": 5, "limit": 3, "seed": 0, "budget": 16}


def run(method, r, statuses, abnormal=None, prepare=0, restart=0):
    """One run of a method; ``statuses`` per query 0, 1, 2 (None: not reached)."""
    rows = [{"kind": "query", "index": i, "status": s, "ns": 10 ** 6 * (i + 1)}
            for i, s in enumerate(statuses) if s is not None]
    return {"method": method, "round": r, "queries": 3, "prepare_ns": prepare, "restart_ns": restart,
            "abnormal": abnormal, "unreached": sum(s is None for s in statuses), "timeouts": 0,
            "rows": rows}


def row(runs, condition="C00"):
    return {"environment": {"e": 1}, "settings": SETTING, "condition": condition,
            "indices": [0, 1, 2], "runs": runs}


def all_decided(special=None):
    special = special or {}
    d = "VERIFIED"
    return [special.get((m, r)) or run(m, r, [d, d, d]) for m in METHODS for r in range(5)]


class Estimate(unittest.TestCase):
    def file(self, rows):
        tmp = tempfile.mkdtemp()
        path = Path(tmp) / "runs.jsonl"
        path.write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")
        return path

    def test_majority_over_planned_queries_and_pairs(self):
        d, u = "VERIFIED", "UNKNOWN"
        # N-guided: query 1 decided in 3 rounds (decided), query 2 in 2 (not); round 4 never
        # reaches query 2, which is UNKNOWN there rather than left out of the count.
        special = {("N-guided", 0): run("N-guided", 0, [d, d, u]),
                   ("N-guided", 1): run("N-guided", 1, [d, d, u]),
                   ("N-guided", 2): run("N-guided", 2, [d, d, d]),
                   ("N-guided", 3): run("N-guided", 3, [d, u, d]),
                   ("N-guided", 4): run("N-guided", 4, [d, u, None], abnormal="exit -9")}
        rows, _ = P.load(self.file([row(all_decided(special))]))
        s = P.condition(rows[0])
        self.assertEqual(s["N-guided"]["decided"], {0: True, 1: True, 2: False})
        self.assertEqual((s["N-guided"]["missing"], s["N-guided"]["unreached"]), (False, 1))
        pairs = {(r["role"], r["method"], r["against"]): r for r in P.estimate({"C00": s})}
        self.assertEqual(len(pairs), len(P.PAIRS))
        r = pairs[("H1", "N-guided", "S-demand")]
        self.assertEqual((r["n"], r["b"], r["c"], r["non_inferior"]), (3, 0, 1, False))
        self.assertTrue(math.isclose(r["lower"], P.bounds(0, 1, 3)[0]))

    def test_time_counts_penalties_restarts_and_preparation(self):
        d = "VERIFIED"
        # S-rust: prepare 1..5 ms (median 3 ms), restart 0 or 2 ms (median 2 ms), and query 2 not
        # reached in 3 rounds: its median time is the 100 ms penalty.
        special = {("S-rust", r): run("S-rust", r, [d, d, None if r < 3 else d],
                                      abnormal=None, prepare=10 ** 6 * (r + 1),
                                      restart=0 if r < 2 else 2 * 10 ** 6) for r in range(5)}
        rows, _ = P.load(self.file([row(all_decided(special))]))
        s = P.condition(rows[0])["S-rust"]
        self.assertEqual(s["decided_count"], 2)  # query 2 decided in 2 rounds only
        total_ms = 3 + 2 + 1 + 2 + 100
        self.assertAlmostEqual(s["ms_per_decided"], total_ms / 2)
        self.assertEqual(s["unreached"], 3)
        plain = P.condition(rows[0])["S-demand"]
        self.assertAlmostEqual(plain["ms_per_decided"], (1 + 2 + 3) / 3)

    def test_two_abnormal_runs_make_a_method_missing(self):
        d = "VERIFIED"
        special = {("S-cut", r): run("S-cut", r, [d, d, d], abnormal="run timeout") for r in (0, 3)}
        rows, _ = P.load(self.file([row(all_decided(special))]))
        pairs = P.estimate({"C00": P.condition(rows[0])})
        cut = [r for r in pairs if r["against"] == "S-cut"]
        self.assertEqual(len(cut), 2)
        self.assertTrue(all(r["missing"] for r in cut))
        self.assertFalse(any(r["missing"] for r in pairs if r["against"] != "S-cut"))

    def test_load_refuses_rows_that_do_not_belong_together(self):
        good = row(all_decided())
        bad = {
            "two environments": [good, {**row(all_decided(), "C01"), "environment": {"e": 2}}],
            "two settings": [good, {**row(all_decided(), "C01"), "settings": {**SETTING, "seed": 1}}],
            "condition twice": [good, good],
            "no indices": [{**good, "indices": []}],
            "a round missing": [{**good, "runs": good["runs"][1:]}],
            "a round twice": [{**good, "runs": good["runs"] + good["runs"][:1]}],
            "other queries": [{**good, "runs": [{**good["runs"][0], "queries": 2}] + good["runs"][1:]}],
            "unplanned query": [{**good, "indices": [0, 1, 5]}],
        }
        for name, rows in bad.items():
            with self.assertRaises(ValueError, msg=name):
                P.load(self.file(rows))
        rows, digest = P.load(self.file([good, row(all_decided(), "C01")]))
        self.assertEqual((len(rows), len(digest)), (2, 64))

    def test_write_keeps_the_digest_and_the_counts(self):
        path = self.file([row(all_decided())])
        out = path.parent / "power.json"
        P.main([str(path), "--write", str(out)])
        doc = json.loads(out.read_text(encoding="utf-8"))
        import hashlib
        self.assertEqual(doc["runs_sha256"], hashlib.sha256(path.read_bytes()).hexdigest())
        c = doc["conditions"]["C00"]["S-demand"]
        self.assertEqual((c["decided_count"], c["false_acceptances"], c["missing"]), (3, 0, False))
        self.assertNotIn("decided", c)

if __name__ == "__main__":
    unittest.main()
