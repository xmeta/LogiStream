import unittest

from logistream.core.ledger import GENESIS, Ledger, MAX_EVENTS
from reproduction.withdrawal_profile import METHODS
from reproduction.withdrawal_stream import batches, run


class WithdrawalStream(unittest.TestCase):
    def test_complete_schedule_and_tip(self):
        history = list(batches())
        self.assertEqual(len(history), 82)
        self.assertEqual(sum(map(len, history)), 118)
        self.assertLessEqual(118, MAX_EVENTS)
        store = Ledger(":memory:")
        self.addCleanup(store.close)
        tip = GENESIS
        for batch in history:
            tip = store.append(tip, batch)
        self.assertEqual(tip, "f0ad128ebbbb866c4f76d4d8ba7e2279619c701f572a067e295732b8d965813d")

    def test_one_round_all_methods(self):
        rows = [run(m, rounds=1) for m in METHODS]
        for row in rows:
            self.assertEqual(row["queries"], 640)
            self.assertEqual(row["records"], 30)
            self.assertGreater(row["stale_checked"], 0)
            self.assertEqual(row["stale_accepted"], 0)
            self.assertGreater(row["replacements"], 0)
            self.assertEqual(row["initial_ns"] + row["updates_ns"], row["total_ns"])
        for key in ("tip", "positives", "stale_checked"):
            self.assertEqual(len({r[key] for r in rows}), 1)
        full, index, cache = rows
        self.assertEqual(full["searches"], 640)
        self.assertGreater(index["index_refs"], 0)
        self.assertLess(index["searches"], full["searches"])
        self.assertEqual(cache["replays"], cache["stale_checked"])
        self.assertEqual(cache["index_refs"], 0)
        with self.assertRaises(ValueError):
            run("index", rounds=10)
