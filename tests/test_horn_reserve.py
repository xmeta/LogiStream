import json
from pathlib import Path
import unittest

from reproduction.horn_alternatives import A, B, CASES, RULES
from reproduction.horn_reserve import Reserved, compare


class ReserveTests(unittest.TestCase):
    def test_withdrawal_regression(self):
        rows = compare([(RULES, 8, CASES["withdraw"] * 16)], 64)["stats"]
        self.assertEqual(rows["legacy"]["lost_cold"], 32)
        for mode in ("cold", "warm", "guard", "strict", "exact", "trace"):
            self.assertEqual(rows[mode]["decided"], 96)

    def test_trace_tracks_both_presence_and_absence(self):
        engine = Reserved(((2, (0, 1)),), 2, "trace")
        for facts, status, hit in (
            ((), "NONDERIVED", False),
            ((1,), "NONDERIVED", True),  # never read past missing 0
            ((0, 1), "VERIFIED", False),
            ((0, 1, 3), "VERIFIED", True),
            ((0,), "NONDERIVED", False),
            ((2,), "VERIFIED", False),
        ):
            answer, _, _, reused = engine.ask(facts, 64)
            self.assertEqual((answer, reused), (status, hit))
            self.assertLessEqual(len(engine._entries), 2)

    def test_incomplete_index_and_replay(self):
        engine = Reserved(RULES, 8, "trace")
        self.assertEqual(engine.ask(A, 5), ("UNKNOWN", None, 5, False))
        self.assertIsNone(engine._producers)
        self.assertEqual(engine.ask(A, 6), ("UNKNOWN", None, 6, False))
        self.assertFalse(engine._entries)
        self.assertEqual(engine.ask(A, 64)[0], "VERIFIED")
        self.assertEqual(engine.ask(A, 1), ("UNKNOWN", None, 1, False))
        self.assertTrue(engine.ask(A, 64)[3])
        engine._entries[0] = ((), True, (999,))
        with self.assertRaises(ValueError):
            engine.ask(A, 64)

    def test_snapshot_and_validation(self):
        body = [0]
        rules = [(1, body)]
        engine = Reserved(rules, 1)
        body.clear()
        rules.clear()
        self.assertEqual(engine.ask((), 32)[0], "NONDERIVED")
        for cap in (True, -1, 1.5):
            with self.assertRaises(ValueError):
                engine.ask((), cap)
        with self.assertRaises(ValueError):
            Reserved((), 1, "bad")

    def test_decision_preservation_across_caps(self):
        streams = [(RULES, 8, (A, B, (), (8,), A, (9,), (), B))]
        for rules in ((), ((2, ()),), ((2, (1,)), (1, (2,)), (1, (0, 0)))):
            subsets = [tuple(i for i in range(3) if mask & (1 << i)) for mask in range(8)]
            streams.append((rules, 2, subsets + subsets[::-1]))
        for cap in range(70):
            compare(streams, cap)  # oracle, original evidence and per-query coverage

    def test_saved_small_cases(self):
        path = Path(__file__).resolve().parents[1] / "results/horn-reserve-dev.jsonl"
        rows = [json.loads(line) for line in path.read_text().splitlines()]
        self.assertEqual(len(rows), 19)
        expected = [dict(case=name, **compare([(RULES, 8, pattern * (96 // len(pattern)))], cap))
                    for name, pattern in CASES.items() for cap in (48, 64, 256)]
        self.assertEqual(rows[:9], expected)
