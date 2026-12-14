import unittest
from collections import Counter
from unittest.mock import patch

from reproduction import gkr_correction_routes_dev as routes
from reproduction.gkr_correction_dev import BATCHES, observe, run


class CorrectionRoutes(unittest.TestCase):
    def test_fixed_stream(self):
        expected = [r["expected"] for r in run()["ledger"]]
        self.assertEqual(len(expected), 20)
        for route in routes.ROUTES:
            with self.subTest(route=route), patch.object(routes, "observe", wraps=observe) as spy:
                answers, trace = routes.run(route)
                self.assertEqual(answers, expected)
                self.assertEqual([t["copied"] for t in trace], [0, 3, 5, 6, 7])
                self.assertEqual([t["appended"] for t in trace], [3, 2, 1, 1, 1])
                local = ["ABC", "A", "B", "B", "ABC"]
                refresh = {"limited": local, "full": ["ABC"] * 5}.get(route, [""] * 5)
                self.assertEqual(["".join(t["refreshed"]) for t in trace], refresh)
                dirty = {"direct": [""] * 5, "full": [""] + ["ABC"] * 4}.get(
                    route, [""] + local[1:])
                self.assertEqual(["".join(t["invalidated"]) for t in trace], dirty)
                paths = Counter(path for t in trace for _, path in t["reads"])
                current = {"direct": dict(direct=15), "lazy": dict(miss=9, hit=6)}
                self.assertEqual(paths, dict(history=3, boundary=2,
                                             **current.get(route, dict(hit=15))))
                self.assertEqual(spy.call_count, sum(map(len, refresh)) + 20 - paths["hit"])

    def test_failed_second_append_preserves_generation(self):
        for route in routes.ROUTES:
            with self.subTest(route=route):
                replay = routes._Replay(route)
                replay.publish(BATCHES[0])
                before = replay.read("A", 2, 1)
                old = replay.state
                undo, fixed = BATCHES[1]
                with self.assertRaisesRegex(ValueError, "duplicate record id"):
                    replay.publish((undo, undo))
                self.assertIs(replay.state, old)
                self.assertEqual(tuple(old[1].log), BATCHES[0])
                self.assertEqual(replay.read("A", 2, 1), before)
                replay.publish((undo, fixed))
                self.assertEqual(replay.read("A", 2, 2)["value"], 26)

    def test_lazy_first_read_only(self):
        replay = routes._Replay("lazy")
        with patch.object(routes, "observe", wraps=observe) as spy:
            for i, batch in enumerate(BATCHES, 1):
                replay.publish(batch)
                self.assertEqual(spy.call_count, (0, 1, 1, 2, 3)[i - 1])
                if i == 2:
                    continue  # Unrelated A correction keeps B's missing result.
                first = replay.read("B", 2, i)
                self.assertEqual(replay.read("B", 2, i), first)
                self.assertEqual(spy.call_count, max(1, i - 1))

    def test_sparse_calibration(self):
        reference = routes.run_calibration("direct")
        for route in routes.ROUTES:
            with self.subTest(route=route):
                report = routes.run_calibration(route)
                self.assertEqual(report["answers"], reference["answers"])
                trace = report["trace"]
                self.assertEqual([t["copied"] for t in trace], [0, 3, 5, 6, 7, 8])
                self.assertEqual([t["appended"] for t in trace], [3, 2, 1, 1, 1, 1])
                self.assertEqual(report["lazy_unfilled"], ["C"] if route == "lazy" else [])
                if route == "lazy":
                    self.assertEqual([t["invalidated"] for t in trace],
                                     [[], ["A"], [], ["B"], ["B"], ["B"]])
                    self.assertTrue(all(not t["refreshed"] for t in trace))
                    self.assertEqual([t["reads"][0][1] for t in trace], ["miss"] * 6)

    def test_history_does_not_replace_current(self):
        options = dict(length=8, density=8, scope="global", mode="matched")
        ref = routes.run_calibration("direct", **options)
        for route in ("full", "limited", "lazy"):
            with self.subTest(route=route):
                report = routes.run_calibration(route, **options)
                self.assertEqual(report["answers"], ref["answers"])
                # Second batch: prior A (31), immediately followed by current A (32).
                self.assertEqual([a["value"] for a in report["answers"][11:13]], [31, 32])
                self.assertEqual(report["trace"][1]["reads"][3:5],
                                 [("A", "history"), ("A", "hit")])
                self.assertEqual(report["lazy_unfilled"], [])
